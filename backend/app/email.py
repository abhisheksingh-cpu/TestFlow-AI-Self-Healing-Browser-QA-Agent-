"""Resend-backed transactional email delivery for workspace invitations."""
import httpx
from html import escape


async def send_invitation_email(*, api_key: str, sender: str, recipient: str,
                                workspace_name: str, inviter_email: str, role: str,
                                invite_url: str) -> None:
    if not api_key or not sender:
        raise RuntimeError("Email delivery is not configured")
    payload = {
        "from": sender,
        "to": [recipient],
        "subject": f"You've been invited to {workspace_name} on TestFlow",
        "html": (
            f"<p>{escape(inviter_email)} invited you to join <strong>{escape(workspace_name)}</strong> as a {escape(role)}.</p>"
            f"<p><a href=\"{escape(invite_url, quote=True)}\">Accept workspace invitation</a></p>"
            "<p>This invitation expires in 7 days and can only be accepted by the invited email address.</p>"
        ),
    }
    async with httpx.AsyncClient(timeout=12.0) as client:
        response = await client.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json=payload,
        )
        response.raise_for_status()
