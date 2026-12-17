import hashlib, hmac, secrets, uuid
from datetime import UTC, datetime, timedelta
from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import and_, or_
from fastapi.responses import JSONResponse
from sqlalchemy import select
from app.db.tables import ActivityRow, AuthSessionRow, InvitationRow, MembershipRow, SettingsPreferenceRow, UserRow, WorkspaceRow, current_workspace_id, current_actor_id
from app.audit import record_activity
from app.email import send_invitation_email
from urllib.parse import quote

router = APIRouter(prefix="/api/auth", tags=["authentication"])

def _expired(value: datetime) -> bool:
    """SQLite may return naive datetimes for timezone=True columns; normalize before comparison."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value <= datetime.now(UTC)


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
    response.set_cookie("testflow_session", token, httponly=True, secure=True, samesite="none", path="/", max_age=1209600)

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
        db.add(ActivityRow(id=uuid.uuid4().hex, workspace_id=ws.id, user_id=user.id, action="account_registered", details={"email": email}))
        token=secrets.token_urlsafe(48)
        db.add(AuthSessionRow(id=hashlib.sha256(token.encode()).hexdigest(),user_id=user.id,workspace_id=ws.id,expires_at=datetime.now(UTC)+timedelta(days=14)))
        await db.commit()
    response=JSONResponse({"user":{"email":email},"workspace":{"id":ws.id,"name":ws.name,"role":"owner"}}, status_code=201); _cookie(response,token); return response

@router.post("/login")
async def login(request: Request):
    body=await request.json(); email=str(body.get("email","")).strip().lower(); password=str(body.get("password",""))
    async with request.app.state.sessions() as db:
        user=(await db.execute(select(UserRow).where(UserRow.email==email))).scalar_one_or_none()
        if not user or not _valid(password,user.password_hash): raise HTTPException(401,"Email or password is incorrect")
        member=(await db.execute(select(MembershipRow).where(MembershipRow.user_id==user.id).order_by(MembershipRow.created_at.desc()))).scalars().first()
        if not member: raise HTTPException(403,"No workspace membership")
        ws=await db.get(WorkspaceRow,member.workspace_id); token=secrets.token_urlsafe(48)
        db.add(AuthSessionRow(id=hashlib.sha256(token.encode()).hexdigest(),user_id=user.id,workspace_id=member.workspace_id,expires_at=datetime.now(UTC)+timedelta(days=14)))
        db.add(ActivityRow(id=uuid.uuid4().hex, workspace_id=member.workspace_id, user_id=user.id, action="account_login", details={}))
        await db.commit()
    response=JSONResponse({"user":{"email":user.email},"workspace":{"id":ws.id,"name":ws.name,"role":member.role}}); _cookie(response,token); return response

@router.post("/logout")
async def logout(request: Request):
    token=request.cookies.get("testflow_session","")
    if token:
        async with request.app.state.sessions() as db:
            row=await db.get(AuthSessionRow,hashlib.sha256(token.encode()).hexdigest())
            if row:
                db.add(ActivityRow(id=uuid.uuid4().hex, workspace_id=row.workspace_id, user_id=row.user_id, action="account_logout", details={}))
                await db.delete(row)
                await db.commit()
    response=JSONResponse({"logged_out":True}); response.delete_cookie("testflow_session",path="/"); return response

@router.get("/me")
async def me(request: Request):
    token=request.cookies.get("testflow_session","")
    if not token: raise HTTPException(401,"Not signed in")
    async with request.app.state.sessions() as db:
        row=await db.get(AuthSessionRow,hashlib.sha256(token.encode()).hexdigest())
        if not row or _expired(row.expires_at): raise HTTPException(401,"Session expired")
        user,ws=await db.get(UserRow,row.user_id),await db.get(WorkspaceRow,row.workspace_id)
        member=(await db.execute(select(MembershipRow).where(MembershipRow.user_id==row.user_id,MembershipRow.workspace_id==row.workspace_id))).scalar_one_or_none()
        if not user or not ws or not member: raise HTTPException(401,"Session invalid")
        return {"user":{"email":user.email},"workspace":{"id":ws.id,"name":ws.name,"role":member.role}}


async def _identity(request: Request):
    token = request.cookies.get("testflow_session", "")
    if not token:
        raise HTTPException(401, "Sign in first")
    async with request.app.state.sessions() as db:
        session = await db.get(AuthSessionRow, hashlib.sha256(token.encode()).hexdigest())
        if not session or _expired(session.expires_at):
            raise HTTPException(401, "Session expired")
        user = await db.get(UserRow, session.user_id)
        member = (await db.execute(select(MembershipRow).where(
            MembershipRow.user_id == session.user_id,
            MembershipRow.workspace_id == session.workspace_id,
        ))).scalar_one_or_none()
        if not user or not member:
            raise HTTPException(401, "Workspace membership is no longer active")
        return session.user_id, user.email, session.workspace_id, member.role


@router.get("/members")
async def list_members(request: Request):
    user_id, email, workspace_id, role = await _identity(request)
    async with request.app.state.sessions() as db:
        rows = (await db.execute(
            select(MembershipRow, UserRow.email).join(UserRow, UserRow.id == MembershipRow.user_id)
            .where(MembershipRow.workspace_id == workspace_id).order_by(MembershipRow.created_at)
        )).all()
        return {"members": [{"user_id": m.user_id, "email": address, "role": m.role, "joined_at": m.created_at.isoformat()} for m, address in rows], "current_user_id": user_id}


@router.post("/invitations", status_code=201)
async def create_invitation(request: Request):
    user_id, email, workspace_id, role = await _identity(request)
    if role not in {"owner", "admin"}:
        raise HTTPException(403, "Only workspace owners and admins can invite members")
    body = await request.json()
    invited_email = str(body.get("email", "")).strip().lower()
    invited_role = str(body.get("role", "member"))
    if "@" not in invited_email or len(invited_email) > 320 or invited_role not in {"admin", "member"}:
        raise HTTPException(422, "Provide a valid email and an admin or member role")
    if role != "owner" and invited_role != "member":
        raise HTTPException(403, "Admins can invite members but cannot grant admin access")
    token = secrets.token_urlsafe(32)
    async with request.app.state.sessions() as db:
        workspace = await db.get(WorkspaceRow, workspace_id)
        if not workspace:
            raise HTTPException(404, "Workspace not found")
        db.add(InvitationRow(id=uuid.uuid4().hex, workspace_id=workspace_id, email=invited_email,
            role=invited_role, token_hash=hashlib.sha256(token.encode()).hexdigest(),
            expires_at=datetime.now(UTC) + timedelta(days=7)))
        db.add(ActivityRow(id=uuid.uuid4().hex, workspace_id=workspace_id, user_id=user_id,
            action="member_invited", details={"email": invited_email, "role": invited_role}))
        await db.commit()
        workspace_name = workspace.name

    settings = request.app.state.settings
    if settings.resend_api_key and settings.email_from and settings.app_base_url:
        invite_url = f"{settings.app_base_url.rstrip('/')}/?invite={quote(token, safe='')}"
        try:
            await send_invitation_email(
                api_key=settings.resend_api_key, sender=settings.email_from,
                recipient=invited_email, workspace_name=workspace_name,
                inviter_email=email, role=invited_role, invite_url=invite_url,
            )
            await record_activity(request.app.state.sessions, "invitation_email_sent",
                workspace_id=workspace_id, user_id=user_id,
                details={"email": invited_email, "role": invited_role, "delivery": "sent"})
            return {"email": invited_email, "role": invited_role, "delivery": "sent",
                    "invite_url": invite_url, "expires_in_days": 7}
        except Exception as exc:
            await record_activity(request.app.state.sessions, "invitation_email_failed",
                workspace_id=workspace_id, user_id=user_id,
                details={"email": invited_email, "error_type": type(exc).__name__})
            return {"email": invited_email, "role": invited_role, "delivery": "failed",
                    "invite_token": token, "expires_in_days": 7,
                    "note": "Email delivery failed. Share this one-time token securely instead."}

    return {"email": invited_email, "role": invited_role, "delivery": "not_configured",
            "invite_token": token, "expires_in_days": 7,
            "note": "Configure RESEND_API_KEY and EMAIL_FROM to send invitations automatically."}


@router.post("/invitations/accept")
async def accept_invitation(request: Request):
    user_id, email, workspace_id, role = await _identity(request)
    body = await request.json()
    token = str(body.get("token", ""))
    if not token:
        raise HTTPException(422, "Invitation token is required")
    async with request.app.state.sessions() as db:
        invite = (await db.execute(select(InvitationRow).where(
            InvitationRow.token_hash == hashlib.sha256(token.encode()).hexdigest()
        ))).scalar_one_or_none()
        if not invite or invite.accepted_at or _expired(invite.expires_at):
            raise HTTPException(404, "Invitation is invalid, expired, or already used")
        if invite.email != email:
            raise HTTPException(403, "This invitation belongs to a different email address")
        exists = (await db.execute(select(MembershipRow).where(
            MembershipRow.user_id == user_id, MembershipRow.workspace_id == invite.workspace_id
        ))).scalar_one_or_none()
        if exists:
            raise HTTPException(409, "You are already a member of this workspace")
        invite.accepted_at = datetime.now(UTC)
        db.add(MembershipRow(id=uuid.uuid4().hex, user_id=user_id, workspace_id=invite.workspace_id, role=invite.role))
        session_token = request.cookies.get("testflow_session", "")
        session_row = await db.get(AuthSessionRow, hashlib.sha256(session_token.encode()).hexdigest()) if session_token else None
        if session_row:
            session_row.workspace_id = invite.workspace_id
        db.add(ActivityRow(id=uuid.uuid4().hex, workspace_id=invite.workspace_id, user_id=user_id,
            action="member_joined", details={"email": email, "role": invite.role}))
        await db.commit()
        return {"accepted": True, "workspace_id": invite.workspace_id, "role": invite.role}


@router.patch("/members/{member_id}")
async def update_member_role(member_id: str, request: Request):
    user_id, email, workspace_id, role = await _identity(request)
    if role != "owner":
        raise HTTPException(403, "Only the workspace owner can change roles")
    body = await request.json()
    new_role = str(body.get("role", ""))
    if new_role not in {"admin", "member"}:
        raise HTTPException(422, "Role must be admin or member")
    async with request.app.state.sessions() as db:
        workspace = (await db.execute(
            select(WorkspaceRow.id).where(WorkspaceRow.id == workspace_id).with_for_update()
        )).scalar_one_or_none()
        if workspace is None:
            raise HTTPException(404, "Workspace not found")
        member = (await db.execute(select(MembershipRow).where(
            MembershipRow.user_id == member_id, MembershipRow.workspace_id == workspace_id
        ).with_for_update())).scalar_one_or_none()
        if not member or member.role == "owner":
            raise HTTPException(404, "Workspace member not found")
        member.role = new_role
        db.add(ActivityRow(id=uuid.uuid4().hex, workspace_id=workspace_id, user_id=user_id,
            action="member_role_changed", details={"member_id": member_id, "role": new_role}))
        await db.commit()
    return {"updated": True, "role": new_role}


@router.delete("/members/{member_id}")
async def remove_member(member_id: str, request: Request):
    user_id, email, workspace_id, role = await _identity(request)
    if role not in {"owner", "admin"}:
        raise HTTPException(403, "Only owners and admins can remove members")
    if member_id == user_id:
        raise HTTPException(409, "You cannot remove your own active membership")
    async with request.app.state.sessions() as db:
        workspace = (await db.execute(
            select(WorkspaceRow.id).where(WorkspaceRow.id == workspace_id).with_for_update()
        )).scalar_one_or_none()
        if workspace is None:
            raise HTTPException(404, "Workspace not found")
        member = (await db.execute(select(MembershipRow).where(
            MembershipRow.user_id == member_id, MembershipRow.workspace_id == workspace_id
        ).with_for_update())).scalar_one_or_none()
        if not member or member.role == "owner" or (role == "admin" and member.role == "admin"):
            raise HTTPException(404, "Workspace member not found")
        await db.delete(member)
        db.add(ActivityRow(id=uuid.uuid4().hex, workspace_id=workspace_id, user_id=user_id,
            action="member_removed", details={"member_id": member_id}))
        await db.commit()
    return {"removed": True}


@router.get("/activity")
async def workspace_activity(request: Request, cursor: str | None = Query(default=None, max_length=64)):
    user_id, email, workspace_id, role = await _identity(request)
    async with request.app.state.sessions() as db:
        statement = select(ActivityRow, UserRow.email).outerjoin(
            UserRow, UserRow.id == ActivityRow.user_id
        ).where(ActivityRow.workspace_id == workspace_id)
        if cursor:
            anchor = await db.get(ActivityRow, cursor)
            if not anchor or anchor.workspace_id != workspace_id:
                raise HTTPException(404, "Activity cursor not found")
            statement = statement.where(or_(
                ActivityRow.created_at < anchor.created_at,
                and_(ActivityRow.created_at == anchor.created_at, ActivityRow.id < anchor.id),
            ))
        rows = (await db.execute(statement.order_by(
            ActivityRow.created_at.desc(), ActivityRow.id.desc()
        ).limit(101))).all()
        events = [{"id": row.id, "action": row.action, "details": row.details,
            "user_id": row.user_id, "actor_email": actor_email,
            "created_at": row.created_at.isoformat()} for row, actor_email in rows[:100]]
        return {"events": events, "next_cursor": events[-1]["id"] if len(rows) > 100 and events else None}

async def require_api_key(request: Request):
    settings=request.app.state.settings
    if settings.demo_mode or request.url.path=="/api/config":
        yield
        return
    token=request.cookies.get("testflow_session","")
    if token:
        async with request.app.state.sessions() as db:
            row=await db.get(AuthSessionRow,hashlib.sha256(token.encode()).hexdigest())
            if row and not _expired(row.expires_at):
                member=(await db.execute(select(MembershipRow).where(MembershipRow.user_id==row.user_id,MembershipRow.workspace_id==row.workspace_id))).scalar_one_or_none()
                if member:
                    marker=current_workspace_id.set(row.workspace_id)
                    actor_marker=current_actor_id.set(row.user_id)
                    try: yield
                    finally:
                        current_actor_id.reset(actor_marker)
                        current_workspace_id.reset(marker)
                    return
    if not settings.api_key:
        raise HTTPException(503, "Live API authentication is not configured")
    key=request.headers.get("X-API-Key","")
    if secrets.compare_digest(key,settings.api_key):
        marker=current_workspace_id.set("legacy")
        actor_marker=current_actor_id.set(None)
        try: yield
        finally:
            current_actor_id.reset(actor_marker)
            current_workspace_id.reset(marker)
        return
    raise HTTPException(401,"Sign in to your TestFlow workspace")


@router.get("/settings")
async def account_settings(request: Request):
    """Return safe, non-secret runtime settings for the signed-in workspace."""
    user_id, email, workspace_id, role = await _identity(request)
    settings = request.app.state.settings
    return {
        "provider": settings.llm_provider,
        "model": settings.active_model,
        "vision_enabled": settings.use_vision,
        "browser_engine": settings.browser_engine,
        "headless": settings.headless,
        "page_timeout_ms": settings.page_timeout_ms,
        "action_timeout_ms": settings.action_timeout_ms,
        "max_steps_default": settings.max_steps_default,
        "max_concurrent_runs": settings.max_concurrent_runs,
        "email_invites_enabled": bool(settings.resend_api_key and settings.email_from and settings.app_base_url),
        "workspace_role": role,
    }


@router.get("/preferences")
async def get_account_preferences(request: Request):
    """Read preferences scoped to the authenticated user and active workspace."""
    user_id, _email, workspace_id, _role = await _identity(request)
    async with request.app.state.sessions() as db:
        row = (await db.execute(select(SettingsPreferenceRow).where(
            SettingsPreferenceRow.user_id == user_id,
            SettingsPreferenceRow.workspace_id == workspace_id,
        ))).scalar_one_or_none()
        data = row.data if row else {}
    return {"profile": data.get("profile", {}), "preferences": data.get("preferences", {})}


@router.put("/preferences")
async def save_account_preferences(request: Request):
    """Persist non-secret profile/preferences for this user in the active workspace."""
    user_id, _email, workspace_id, _role = await _identity(request)
    body = await request.json()
    if not isinstance(body, dict) or set(body) - {"profile", "preferences"}:
        raise HTTPException(422, "Expected profile and preferences objects")
    profile = body.get("profile", {})
    preferences = body.get("preferences", {})
    if not isinstance(profile, dict) or not isinstance(preferences, dict):
        raise HTTPException(422, "Profile and preferences must be objects")
    if set(preferences) - {"toggles", "selects"}:
        raise HTTPException(422, "Only non-secret toggles and select preferences can be stored")
    toggles = preferences.get("toggles", {})
    selects = preferences.get("selects", {})
    if not isinstance(toggles, dict) or not isinstance(selects, dict):
        raise HTTPException(422, "Toggle and select preferences must be objects")
    if any(not isinstance(key, str) or not isinstance(value, bool) for key, value in toggles.items()):
        raise HTTPException(422, "Toggle preferences must map names to booleans")
    if any(not isinstance(key, str) or not isinstance(value, str) or len(value) > 120 for key, value in selects.items()):
        raise HTTPException(422, "Select preferences must map names to short text values")
    if len(str(body)) > 24000:
        raise HTTPException(413, "Settings payload is too large")
    first_name = str(profile.get("firstName", "")).strip()
    last_name = str(profile.get("lastName", "")).strip()
    if len(first_name) > 80 or len(last_name) > 80:
        raise HTTPException(422, "Profile names must be at most 80 characters")
    safe_profile = {"firstName": first_name, "lastName": last_name}
    safe_preferences = {"toggles": toggles, "selects": selects}
    async with request.app.state.sessions() as db:
        row = (await db.execute(select(SettingsPreferenceRow).where(
            SettingsPreferenceRow.user_id == user_id,
            SettingsPreferenceRow.workspace_id == workspace_id,
        ))).scalar_one_or_none()
        if row is None:
            row = SettingsPreferenceRow(
                id=uuid.uuid4().hex, user_id=user_id, workspace_id=workspace_id,
                data={"profile": safe_profile, "preferences": safe_preferences},
            )
            db.add(row)
        else:
            row.data = {"profile": safe_profile, "preferences": safe_preferences}
        await db.commit()
    return {"saved": True, "profile": safe_profile, "preferences": safe_preferences}


@router.patch("/workspace")
async def rename_workspace(request: Request):
    user_id, email, workspace_id, role = await _identity(request)
    if role not in {"owner", "admin"}:
        raise HTTPException(403, "Only workspace owners and admins can rename this workspace")
    body = await request.json()
    name = str(body.get("name", "")).strip()
    if not name or len(name) > 100:
        raise HTTPException(422, "Workspace name must contain 1 to 100 characters")
    async with request.app.state.sessions() as db:
        workspace = await db.get(WorkspaceRow, workspace_id)
        if not workspace:
            raise HTTPException(404, "Workspace not found")
        previous = workspace.name
        workspace.name = name
        db.add(ActivityRow(id=uuid.uuid4().hex, workspace_id=workspace_id, user_id=user_id,
            action="workspace_renamed", details={"previous_name": previous, "name": name}))
        await db.commit()
    return {"workspace": {"id": workspace_id, "name": name, "role": role}}


@router.post("/password")
async def change_password(request: Request):
    user_id, email, workspace_id, role = await _identity(request)
    body = await request.json()
    current = str(body.get("current_password", ""))
    new = str(body.get("new_password", ""))
    if not 12 <= len(new) <= 256:
        raise HTTPException(422, "New password must be at least 12 characters")
    async with request.app.state.sessions() as db:
        user = await db.get(UserRow, user_id)
        if not user or not _valid(current, user.password_hash):
            raise HTTPException(400, "Current password is incorrect")
        user.password_hash = _hash(new)
        db.add(ActivityRow(id=uuid.uuid4().hex, workspace_id=workspace_id, user_id=user_id,
            action="account_password_changed", details={}))
        await db.commit()
    return {"updated": True}
