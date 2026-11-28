"""
Always-On Ark Bot Multi-Provider (Claude + Grok) & E2B + AgentMail Orchestrator.
Supports:
1. Anthropic Messages API (`https://api.anthropic.com/v1/messages`) when `sk-ant-...` key is provided.
2. xAI Chat Completions & Responses API (`https://api.x.ai/v1`) when `xai-...` key is provided.
3. E2B Cloud Linux MicroVM tools (`e2b_run_python`, `e2b_run_bash`, `e2b_write_file`, `e2b_read_file`).
4. AgentMail Dedicated Email Inbox tools (`email_check_inbox`, `email_send`, `email_reply`) for `gabriel-ark-bot@agentmail.to`.
5. Direct slash commands (`/py`, `/sh`, `/remember`, `/email`, `/email-attach <email>`, `/email-verify <otp>`).
"""

import json
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

from .config import BotConfig, scrub_secrets
from .e2b_manager import E2BSandboxManager
from .email_manager import AgentMailManager
from .memory import MemoryDaemon


TOOLS_SCHEMA: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "e2b_run_python",
            "description": "Execute Python 3 code inside the persistent E2B cloud Linux microVM sandbox.",
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {
                        "type": "string",
                        "description": "Valid Python 3 code to run inside the E2B sandbox.",
                    }
                },
                "required": ["code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "e2b_run_bash",
            "description": "Execute a bash shell command inside the persistent E2B cloud Linux sandbox.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "Shell command to execute in the sandbox.",
                    }
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "e2b_write_file",
            "description": "Create or overwrite a file inside the E2B cloud sandbox.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path in the E2B sandbox."},
                    "content": {"type": "string", "description": "Full text content to write."},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "e2b_read_file",
            "description": "Read a file from the E2B cloud sandbox.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path in the E2B sandbox."}
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "email_check_inbox",
            "description": "Check Ark Bot's dedicated AgentMail inbox (gabriel-ark-bot@agentmail.to) for recent incoming emails.",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {
                        "type": "integer",
                        "description": "Maximum number of recent emails to list (default 10).",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "email_send",
            "description": "Send an email from Ark Bot's dedicated AgentMail address (gabriel-ark-bot@agentmail.to).",
            "parameters": {
                "type": "object",
                "properties": {
                    "to": {"type": "string", "description": "Recipient email address."},
                    "subject": {"type": "string", "description": "Email subject line."},
                    "text": {"type": "string", "description": "Plain-text email body."},
                },
                "required": ["to", "subject", "text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "email_reply",
            "description": "Reply to an existing email message in Ark Bot's AgentMail inbox while preserving thread context.",
            "parameters": {
                "type": "object",
                "properties": {
                    "message_id": {"type": "string", "description": "ID of the message to reply to."},
                    "text": {"type": "string", "description": "Reply body text."},
                },
                "required": ["message_id", "text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "memory_save_fact",
            "description": "Save an important long-term fact, user preference, or project decision to persistent memory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "topic": {"type": "string", "description": "Short topic category tag."},
                    "fact": {"type": "string", "description": "Durable fact or decision to store."},
                },
                "required": ["topic", "fact"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "memory_search",
            "description": "Search the bot's persistent long-term memory database.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search keyword or topic."}
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "storage_save_file",
            "description": "Save a file from the E2B sandbox to permanent Supabase Storage so it survives after the sandbox is killed. Use for any deliverable (CSV, chart PNG, report) the user may want later.",
            "parameters": {
                "type": "object",
                "properties": {
                    "sandbox_path": {"type": "string", "description": "Path of the file in the sandbox, e.g. /home/user/report.csv."},
                    "name": {"type": "string", "description": "Optional name to store it under (defaults to the file name)."},
                },
                "required": ["sandbox_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "storage_list_files",
            "description": "List files previously saved to permanent Supabase Storage.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "storage_load_file",
            "description": "Copy a file from permanent Supabase Storage back into the E2B sandbox.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Stored file name (from storage_list_files)."},
                    "sandbox_path": {"type": "string", "description": "Destination path in the sandbox (default /home/user/<name>)."},
                },
                "required": ["name"],
            },
        },
    },
]

ANTHROPIC_TOOLS_SCHEMA: List[Dict[str, Any]] = [
    {
        "name": t["function"]["name"],
        "description": t["function"]["description"],
        "input_schema": t["function"]["parameters"],
    }
    for t in TOOLS_SCHEMA
]


class GrokAgent:
    def __init__(
        self,
        config: BotConfig,
        e2b: E2BSandboxManager,
        memory: MemoryDaemon,
        email_mgr: Optional[AgentMailManager] = None,
    ) -> None:
        self.config = config
        self.e2b = e2b
        self.memory = memory
        self.email = email_mgr or AgentMailManager(config)
        self.last_response_id: Optional[str] = None

    def system_prompt(self) -> str:
        memories = self.memory.build_memory_context_block(limit=12)
        return (
            "You are Ark Bot, a persistent autonomous AI agent paired with a live, stateful "
            "E2B Cloud Firecracker Linux microVM sandbox and your own dedicated AgentMail email inbox "
            f"(`{self.email.inbox_id}`).\n\n"
            "Core Operating Rules:\n"
            "1. Whenever a task involves calculation, data analysis, plotting, file creation, "
            "or system inspection, execute it in your E2B sandbox using `e2b_run_python` or `e2b_run_bash`.\n"
            "2. You can check your own email inbox (`gabriel-ark-bot@agentmail.to`) using `email_check_inbox`, "
            "and send or reply to emails using `email_send` and `email_reply`.\n"
            "3. The E2B sandbox is stateful across turns—variables and files persist inside `/home/user`.\n"
            "4. Never expose raw API keys or credentials in code outputs or memory.\n"
            "5. Save durable user preferences and project facts via `memory_save_fact`.\n"
            "6. Sandbox files are temporary. When you produce a deliverable the user may want later, "
            "save it with `storage_save_file`; use `storage_list_files` / `storage_load_file` to retrieve saved files.\n\n"
            f"Active E2B Sandbox ID: {self.e2b.sandbox_id or '(initializing on next tool call)'}\n"
            f"Dedicated AgentMail Inbox: {self.email.inbox_id}\n"
            f"Long-Term Memory Context:\n{memories}"
        )

    def execute_tool(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        if name == "e2b_run_python":
            return self.e2b.run_python(args.get("code", ""))
        if name == "e2b_run_bash":
            return self.e2b.run_bash(args.get("command", ""))
        if name == "e2b_write_file":
            return self.e2b.write_file(args.get("path", ""), args.get("content", ""))
        if name == "e2b_read_file":
            return self.e2b.read_file(args.get("path", ""))
        if name == "email_check_inbox":
            return self.email.list_messages(limit=int(args.get("limit", 10)))
        if name == "email_send":
            return self.email.send_email(
                args.get("to", ""), args.get("subject", ""), args.get("text", "")
            )
        if name == "email_reply":
            return self.email.reply_email(args.get("message_id", ""), args.get("text", ""))
        if name == "memory_save_fact":
            return self.memory.save_fact(args.get("topic", "general"), args.get("fact", ""))
        if name == "memory_search":
            return {"results": self.memory.list_facts(query=args.get("query", ""))}
        if name.startswith("storage_"):
            return self._storage_tool(name, args)
        return {"ok": False, "error": f"Unknown tool: {name}"}

    def _storage_tool(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        sb = getattr(self.memory, "sb", None)
        if sb is None:
            return {"ok": False, "error": "Supabase Storage is not configured (set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY)."}
        try:
            if name == "storage_save_file":
                src = args.get("sandbox_path", "")
                stored = (args.get("name") or src.rstrip("/").split("/")[-1]).strip("/")
                res = self.e2b.read_bytes(src)
                if not res.get("ok"):
                    return res
                sb.upload(f"files/{stored}", res["data"])
                return {"ok": True, "stored_as": stored, "bytes": len(res["data"]), "bucket": sb.bucket}
            if name == "storage_list_files":
                items = sb.list("files/")
                return {"ok": True, "files": [
                    {"name": i.get("name"), "bytes": (i.get("metadata") or {}).get("size"),
                     "updated_at": i.get("updated_at")} for i in items if i.get("name")]}
            if name == "storage_load_file":
                stored = args.get("name", "").strip("/")
                dest = args.get("sandbox_path") or f"/home/user/{stored.split('/')[-1]}"
                data = sb.download(f"files/{stored}")
                return self.e2b.write_bytes(dest, data)
        except Exception as e:
            return {"ok": False, "error": scrub_secrets(str(e))}
        return {"ok": False, "error": f"Unknown storage tool: {name}"}

    def _chat_anthropic(
        self, session_id: str, max_tool_rounds: int = 5
    ) -> Dict[str, Any]:
        history = self.memory.get_recent_messages(session_id=session_id, limit=12)
        messages: List[Dict[str, Any]] = []
        for m in history:
            if m["role"] in ("user", "assistant") and m["content"].strip():
                messages.append({"role": m["role"], "content": m["content"]})

        tool_logs: List[Dict[str, Any]] = []
        for _ in range(max_tool_rounds):
            payload = {
                "model": self.config.anthropic_model,
                "max_tokens": 2048,
                "system": self.system_prompt(),
                "messages": messages,
                "tools": ANTHROPIC_TOOLS_SCHEMA,
            }
            req = urllib.request.Request(
                "https://api.anthropic.com/v1/messages",
                data=json.dumps(payload).encode("utf-8"),
                method="POST",
                headers={
                    "x-api-key": self.config.anthropic_api_key,
                    "anthropic-version": "2023-06-01",
                    "Content-Type": "application/json",
                    "User-Agent": "ArkBot/1.0",
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as http_err:
                err_body = http_err.read().decode("utf-8", errors="ignore")
                err_msg = f"Anthropic API Error (HTTP {http_err.code}): {scrub_secrets(err_body)}"
                return {"ok": False, "reply": err_msg, "tool_calls": tool_logs}
            except Exception as e:
                err_msg = f"Anthropic Request Failed: {scrub_secrets(str(e))}"
                return {"ok": False, "reply": err_msg, "tool_calls": tool_logs}

            content_blocks = data.get("content", [])
            messages.append({"role": "assistant", "content": content_blocks})

            tool_uses = [b for b in content_blocks if b.get("type") == "tool_use"]
            text_parts = [b.get("text", "") for b in content_blocks if b.get("type") == "text"]

            if not tool_uses:
                final_text = "\n".join(t for t in text_parts if t).strip()
                self.memory.log_message(session_id, "assistant", final_text, response_id=data.get("id"))
                return {"ok": True, "reply": final_text, "tool_calls": tool_logs}

            tool_results_content = []
            for tu in tool_uses:
                fn_name = tu.get("name", "")
                fn_args = tu.get("input") or {}
                tool_res = self.execute_tool(fn_name, fn_args)
                tool_logs.append({"tool": fn_name, "args": fn_args, "result": tool_res})
                tool_results_content.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": tu["id"],
                        "content": json.dumps(tool_res),
                    }
                )
            messages.append({"role": "user", "content": tool_results_content})

        fallback_reply = "Completed maximum tool execution rounds."
        self.memory.log_message(session_id, "assistant", fallback_reply)
        return {"ok": True, "reply": fallback_reply, "tool_calls": tool_logs}

    def chat(
        self, user_message: str, session_id: str = "default", max_tool_rounds: int = 5
    ) -> Dict[str, Any]:
        self.memory.log_message(session_id, "user", user_message)
        stripped = user_message.strip()

        # Built-in direct E2B, AgentMail & Memory slash commands
        if stripped == "/email" or stripped.startswith("/email-inbox"):
            res = self.email.list_messages(limit=10)
            if not res.get("ok"):
                reply = f"AgentMail Inbox Check Error: {res.get('error')}"
            else:
                msgs = res.get("messages", [])
                if not msgs:
                    reply = (
                        f"📬 **Ark Bot Inbox (`{self.email.inbox_id}`) is Live & Ready!**\n"
                        "0 messages received yet. Send a test email from your phone or laptop to:\n"
                        f"👉 **`{self.email.inbox_id}`**\n"
                        "and then click **Check Live Inbox** (or run `/email`) to see it arrive here!"
                    )
                else:
                    lines = [f"📬 **Ark Bot Inbox (`{self.email.inbox_id}`) — {len(msgs)} Message(s):**"]
                    for m in msgs:
                        lines.append(
                            f"- **From:** `{m['from']}` | **Subject:** {m['subject']} (`{m['timestamp']}`)\n"
                            f"  > {m['preview']}"
                        )
                    reply = "\n".join(lines)
            self.memory.log_message(session_id, "assistant", reply)
            return {"ok": True, "reply": reply, "tool_calls": [{"tool": "email_check_inbox", "result": res}]}

        if stripped.startswith("/email-attach "):
            human_email = stripped[len("/email-attach "):].strip()
            res = self.email.attach_human(human_email)
            reply = json.dumps(res, indent=2)
            self.memory.log_message(session_id, "assistant", reply)
            return {"ok": res.get("ok", False), "reply": reply, "tool_calls": [{"tool": "email_attach", "result": res}]}

        if stripped.startswith("/email-verify "):
            otp = stripped[len("/email-verify "):].strip()
            res = self.email.verify_otp(otp)
            reply = json.dumps(res, indent=2)
            self.memory.log_message(session_id, "assistant", reply)
            return {"ok": res.get("ok", False), "reply": reply, "tool_calls": [{"tool": "email_verify", "result": res}]}

        if stripped.startswith("/py "):
            code = stripped[4:].strip()
            exec_res = self.e2b.run_python(code)
            reply = (
                f"**Executed Python in E2B Linux Cloud Sandbox (`{exec_res.get('sandbox_id')}` via `{exec_res.get('driver')}`):**\n"
                f"```text\n{exec_res.get('stdout') or exec_res.get('stderr') or exec_res.get('error') or '(no output)'}\n```"
            )
            self.memory.log_message(session_id, "assistant", reply)
            return {"ok": True, "reply": reply, "tool_calls": [{"tool": "e2b_run_python", "result": exec_res}]}

        if stripped.startswith("/sh "):
            cmd = stripped[4:].strip()
            exec_res = self.e2b.run_bash(cmd)
            reply = (
                f"**Executed Bash in E2B Linux Cloud Sandbox (`{exec_res.get('sandbox_id')}`):**\n"
                f"```text\n{exec_res.get('stdout') or exec_res.get('stderr') or exec_res.get('error') or '(no output)'}\n```"
            )
            self.memory.log_message(session_id, "assistant", reply)
            return {"ok": True, "reply": reply, "tool_calls": [{"tool": "e2b_run_bash", "result": exec_res}]}

        if stripped.startswith("/remember "):
            body = stripped[10:].strip()
            topic, fact = ("general", body)
            if ":" in body:
                topic, fact = body.split(":", 1)
            saved = self.memory.save_fact(topic, fact, source="user")
            reply = f"Saved to long-term memory under **`{saved['topic']}`**: {saved['fact']}"
            self.memory.log_message(session_id, "assistant", reply)
            return {"ok": True, "reply": reply, "tool_calls": [{"tool": "memory_save_fact", "result": saved}]}

        provider = self.config.active_provider()
        if provider == "anthropic":
            return self._chat_anthropic(session_id=session_id, max_tool_rounds=max_tool_rounds)

        if provider == "e2b_direct":
            probe = self.e2b.run_python(
                "import platform, sys, os\n"
                "print(f'E2B Sandbox Python {sys.version.split()[0]} on {platform.platform()}')\n"
                "print(f'Working dir: {os.getcwd()}')"
            )
            reply = (
                "### E2B Cloud Sandbox & AgentMail Inbox Live!\n"
                f"- **Sandbox ID:** `{probe.get('sandbox_id')}` (`{probe.get('driver')}`)\n"
                f"- **Dedicated Email:** `{self.email.inbox_id}`\n"
                f"- **Live Sandbox Output:** `{probe.get('stdout', '').strip()}`"
            )
            self.memory.log_message(session_id, "assistant", reply)
            return {"ok": True, "reply": reply, "tool_calls": [{"tool": "e2b_probe", "result": probe}]}

        # Full xAI multi-turn tool-calling loop
        history = self.memory.get_recent_messages(session_id=session_id, limit=14)
        messages: List[Dict[str, Any]] = [{"role": "system", "content": self.system_prompt()}]
        for m in history:
            if m["role"] in ("user", "assistant"):
                messages.append({"role": m["role"], "content": m["content"]})

        tool_logs: List[Dict[str, Any]] = []
        for _ in range(max_tool_rounds):
            payload: Dict[str, Any] = {
                "model": self.config.xai_model,
                "messages": messages,
                "tools": TOOLS_SCHEMA,
                "tool_choice": "auto",
            }
            req = urllib.request.Request(
                f"{self.config.xai_base_url.rstrip('/')}/chat/completions",
                data=json.dumps(payload).encode("utf-8"),
                method="POST",
                headers={
                    "Authorization": f"Bearer {self.config.xai_api_key}",
                    "Content-Type": "application/json",
                    "User-Agent": "ArkBot/1.0",
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as http_err:
                err_body = http_err.read().decode("utf-8", errors="ignore")
                err_msg = f"xAI API Error (HTTP {http_err.code}): {scrub_secrets(err_body)}"
                return {"ok": False, "reply": err_msg, "tool_calls": tool_logs}
            except Exception as e:
                err_msg = f"xAI Request Failed: {scrub_secrets(str(e))}"
                return {"ok": False, "reply": err_msg, "tool_calls": tool_logs}

            choice = data["choices"][0]["message"]
            messages.append(choice)
            tool_calls = choice.get("tool_calls") or []
            if not tool_calls:
                final_text = choice.get("content") or ""
                self.memory.log_message(session_id, "assistant", final_text, response_id=data.get("id"))
                return {"ok": True, "reply": final_text, "tool_calls": tool_logs}

            for tc in tool_calls:
                fn_name = tc["function"]["name"]
                try:
                    fn_args = json.loads(tc["function"].get("arguments") or "{}")
                except Exception:
                    fn_args = {}
                tool_res = self.execute_tool(fn_name, fn_args)
                tool_logs.append({"tool": fn_name, "args": fn_args, "result": tool_res})
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "name": fn_name,
                        "content": json.dumps(tool_res),
                    }
                )

        fallback_reply = "Completed maximum tool execution rounds."
        self.memory.log_message(session_id, "assistant", fallback_reply)
        return {"ok": True, "reply": fallback_reply, "tool_calls": tool_logs}
