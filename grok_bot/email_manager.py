"""
AgentMail Dedicated Inbox Manager for Ark Bot.
Manages Ark Bot's live @agentmail.to inbox (`gabriel-ark-bot@agentmail.to`):
- Lists and reads incoming emails in real time.
- Sends new emails and replies inside existing email threads.
- Supports attaching a human owner email (`attach_human`) and verifying the 6-digit OTP (`verify_otp`)
  to unlock outbound sending.
"""

from typing import Any, Dict, List, Optional

from .config import BotConfig, scrub_secrets


class AgentMailManager:
    def __init__(self, config: BotConfig) -> None:
        self.config = config
        self.inbox_id = config.agentmail_inbox_id or "gabriel-ark-bot@agentmail.to"
        self._client: Any = None

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        if not self.config.agentmail_api_key:
            return None
        try:
            from agentmail import AgentMail  # type: ignore

            self._client = AgentMail(api_key=self.config.agentmail_api_key)
            return self._client
        except Exception:
            return None

    def list_messages(self, limit: int = 10) -> Dict[str, Any]:
        client = self._get_client()
        if client is None:
            return {"ok": False, "error": "AGENTMAIL_API_KEY not configured or agentmail not installed."}
        try:
            resp = client.inboxes.messages.list(self.inbox_id, limit=limit)
            raw_msgs = getattr(resp, "messages", []) or []
            items: List[Dict[str, Any]] = []
            for m in raw_msgs:
                msg_id = getattr(m, "message_id", None) or getattr(m, "id", "")
                sender = getattr(m, "from_", None) or getattr(m, "sender", "")
                subject = getattr(m, "subject", "(no subject)")
                preview = getattr(m, "preview", "") or getattr(m, "text", "")
                timestamp = str(getattr(m, "timestamp", "") or getattr(m, "created_at", ""))
                items.append(
                    {
                        "message_id": str(msg_id),
                        "from": str(sender),
                        "subject": str(subject),
                        "preview": scrub_secrets(str(preview)[:500]),
                        "timestamp": timestamp,
                    }
                )
            return {
                "ok": True,
                "inbox": self.inbox_id,
                "count": len(items),
                "messages": items,
            }
        except Exception as e:
            return {"ok": False, "inbox": self.inbox_id, "error": scrub_secrets(str(e))}

    def send_email(self, to: str, subject: str, text: str) -> Dict[str, Any]:
        client = self._get_client()
        if client is None:
            return {"ok": False, "error": "AGENTMAIL_API_KEY not configured."}
        try:
            resp = client.inboxes.messages.send(
                self.inbox_id,
                to=to.strip(),
                subject=subject.strip(),
                text=text,
            )
            return {
                "ok": True,
                "from": self.inbox_id,
                "to": to.strip(),
                "subject": subject.strip(),
                "message_id": str(getattr(resp, "message_id", "sent")),
            }
        except Exception as e:
            return {"ok": False, "from": self.inbox_id, "error": scrub_secrets(str(e))}

    def reply_email(self, message_id: str, text: str) -> Dict[str, Any]:
        client = self._get_client()
        if client is None:
            return {"ok": False, "error": "AGENTMAIL_API_KEY not configured."}
        try:
            resp = client.inboxes.messages.reply(
                self.inbox_id,
                message_id.strip(),
                text=text,
            )
            return {
                "ok": True,
                "from": self.inbox_id,
                "replied_to": message_id.strip(),
                "message_id": str(getattr(resp, "message_id", "sent")),
            }
        except Exception as e:
            return {"ok": False, "from": self.inbox_id, "error": scrub_secrets(str(e))}

    def attach_human(self, human_email: str) -> Dict[str, Any]:
        client = self._get_client()
        if client is None:
            return {"ok": False, "error": "AGENTMAIL_API_KEY not configured."}
        try:
            client.agent.attach_human(human_email=human_email.strip())
            return {
                "ok": True,
                "inbox": self.inbox_id,
                "human_email": human_email.strip(),
                "status": "6-digit OTP verification code sent to your email. Run `/email-verify <code>` to complete verification.",
            }
        except Exception as e:
            return {"ok": False, "error": scrub_secrets(str(e))}

    def verify_otp(self, otp_code: str) -> Dict[str, Any]:
        client = self._get_client()
        if client is None:
            return {"ok": False, "error": "AGENTMAIL_API_KEY not configured."}
        try:
            resp = client.agent.verify(otp_code=otp_code.strip())
            return {
                "ok": True,
                "inbox": self.inbox_id,
                "verified": True,
                "details": str(resp),
            }
        except Exception as e:
            return {"ok": False, "error": scrub_secrets(str(e))}
