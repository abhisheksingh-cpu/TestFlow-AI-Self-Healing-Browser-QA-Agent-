import hashlib, hmac, secrets, uuid
from datetime import UTC, datetime, timedelta
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from app.db.tables import AuthSessionRow, MembershipRow, UserRow, WorkspaceRow, current_workspace_id

router = APIRouter(prefix="/api/auth", tags=["authentication"])

def _hash(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    return salt.hex() + ":" + hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310000).hex()

def _valid(password, stored):
    try:
        salt, digest = stored.split(":", 1)
        return hmac.compare_digest(_hash(password, bytes.fromhex(salt)).split(":", 1)[1], digest)
    except (ValueError, TypeError):
        return False

def _cookie(response, token):
    response.set_cookie("testflow_session", token, httponly=True, secure=True, samesite="lax", path="/", max_age=1209600)

@router.post("/register", status_code=201)
async def register(request: Request):
    body = await request.json()
    email, password = str(body.get("email","")).strip().lower(), str(body.get("password",""))
    name = str(body.get("workspace_name","My workspace")).strip()[:100] or "My workspace"
    if "@" not in email or len(email)>320 or not 12<=len(password)<=256:
        raise HTTPException(422, "Enter a valid email and a password of at least 12 characters")
    async with request.app.state.sessions() as db:
        if (await db.execute(select(UserRow).where(UserRow.email==email))).scalar_one_or_none():
            raise HTTPException(409, "Account already exists")
        user, ws = UserRow(id=uuid.uuid4().hex,email=email,password_hash=_hash(password)), WorkspaceRow(id=uuid.uuid4().hex,name=name)
        db.add_all([user,ws]); await db.flush()
        db.add(MembershipRow(id=uuid.uuid4().hex,user_id=user.id,workspace_id=ws.id,role="owner"))
        token=secrets.token_urlsafe(48)
        db.add(AuthSessionRow(id=hashlib.sha256(token.encode()).hexdigest(),user_id=user.id,workspace_id=ws.id,expires_at=datetime.now(UTC)+timedelta(days=14)))
        await db.commit()
    response=JSONResponse({"user":{"email":email},"workspace":{"id":ws.id,"name":ws.name,"role":"owner"}}); _cookie(response,token); return response

@router.post("/login")
async def login(request: Request):
    body=await request.json(); email=str(body.get("email","")).strip().lower(); password=str(body.get("password",""))
    async with request.app.state.sessions() as db:
        user=(await db.execute(select(UserRow).where(UserRow.email==email))).scalar_one_or_none()
        if not user or not _valid(password,user.password_hash): raise HTTPException(401,"Email or password is incorrect")
        member=(await db.execute(select(MembershipRow).where(MembershipRow.user_id==user.id).order_by(MembershipRow.created_at))).scalars().first()
        if not member: raise HTTPException(403,"No workspace membership")
        ws=await db.get(WorkspaceRow,member.workspace_id); token=secrets.token_urlsafe(48)
        db.add(AuthSessionRow(id=hashlib.sha256(token.encode()).hexdigest(),user_id=user.id,workspace_id=member.workspace_id,expires_at=datetime.now(UTC)+timedelta(days=14))); await db.commit()
    response=JSONResponse({"user":{"email":user.email},"workspace":{"id":ws.id,"name":ws.name,"role":member.role}}); _cookie(response,token); return response

@router.post("/logout")
async def logout(request: Request):
    token=request.cookies.get("testflow_session","")
    if token:
        async with request.app.state.sessions() as db:
            row=await db.get(AuthSessionRow,hashlib.sha256(token.encode()).hexdigest())
            if row: await db.delete(row); await db.commit()
    response=JSONResponse({"logged_out":True}); response.delete_cookie("testflow_session",path="/"); return response

@router.get("/me")
async def me(request: Request):
    token=request.cookies.get("testflow_session","")
    if not token: raise HTTPException(401,"Not signed in")
    async with request.app.state.sessions() as db:
        row=await db.get(AuthSessionRow,hashlib.sha256(token.encode()).hexdigest())
        if not row or row.expires_at<=datetime.now(UTC): raise HTTPException(401,"Session expired")
        user,ws=await db.get(UserRow,row.user_id),await db.get(WorkspaceRow,row.workspace_id)
        member=(await db.execute(select(MembershipRow).where(MembershipRow.user_id==row.user_id,MembershipRow.workspace_id==row.workspace_id))).scalar_one_or_none()
        if not user or not ws or not member: raise HTTPException(401,"Session invalid")
        return {"user":{"email":user.email},"workspace":{"id":ws.id,"name":ws.name,"role":member.role}}

async def require_api_key(request: Request):
    settings=request.app.state.settings
    if settings.demo_mode or request.url.path=="/api/config": return
    token=request.cookies.get("testflow_session","")
    if token:
        async with request.app.state.sessions() as db:
            row=await db.get(AuthSessionRow,hashlib.sha256(token.encode()).hexdigest())
            if row and row.expires_at>datetime.now(UTC):
                member=(await db.execute(select(MembershipRow).where(MembershipRow.user_id==row.user_id,MembershipRow.workspace_id==row.workspace_id))).scalar_one_or_none()
                if member:
                    marker=current_workspace_id.set(row.workspace_id)
                    try: yield
                    finally: current_workspace_id.reset(marker)
                    return
    key=request.headers.get("X-API-Key","")
    if settings.api_key and secrets.compare_digest(key,settings.api_key):
        marker=current_workspace_id.set("legacy")
        try: yield
        finally: current_workspace_id.reset(marker)
        return
    raise HTTPException(401,"Sign in to your TestFlow workspace")
