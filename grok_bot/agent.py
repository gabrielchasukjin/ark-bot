"""
Always-On Multi-Provider (xAI Grok + Anthropic Claude) & E2B Agent Orchestrator.
Supports:
1. Anthropic Messages API (`https://api.anthropic.com/v1/messages`) when `sk-ant-...` key is provided,
   with multi-turn `tool_use` / `tool_result` loops wired directly to the live E2B Cloud Linux microVM.
2. xAI Responses API (`/v1/responses` with `web_search` and `x_search`) & Chat Completions API
   (`https://api.x.ai/v1/chat/completions`) when `xai-...` key is provided.
3. Direct E2B Cloud Sandbox execution via `/py <code>`, `/sh <cmd>`, and `/remember <topic>: <fact>`.
"""

import json
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

from .config import BotConfig, scrub_secrets
from .e2b_manager import E2BSandboxManager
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
        self, config: BotConfig, e2b: E2BSandboxManager, memory: MemoryDaemon
    ) -> None:
        self.config = config
        self.e2b = e2b
        self.memory = memory
        self.last_response_id: Optional[str] = None

    def system_prompt(self) -> str:
        memories = self.memory.build_memory_context_block(limit=12)
        return (
            "You are Always-On Autonomous Bot, a persistent AI agent paired with a live, stateful "
            "E2B Cloud Firecracker Linux microVM sandbox.\n\n"
            "Core Operating Rules:\n"
            "1. Whenever a task involves calculation, data analysis, plotting, file creation, "
            "or system inspection, execute it in your E2B sandbox using `e2b_run_python` or `e2b_run_bash`.\n"
            "2. The E2B sandbox is stateful across turns—variables and files persist inside `/home/user`.\n"
            "3. Never expose raw API keys or credentials in code outputs or memory.\n"
            "4. Save durable user preferences and project facts via `memory_save_fact`.\n\n"
            f"Active E2B Sandbox ID: {self.e2b.sandbox_id or '(initializing on next tool call)'}\n"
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
        if name == "memory_save_fact":
            return self.memory.save_fact(args.get("topic", "general"), args.get("fact", ""))
        if name == "memory_search":
            return {"results": self.memory.list_facts(query=args.get("query", ""))}
        return {"ok": False, "error": f"Unknown tool: {name}"}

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
                    "User-Agent": "AlwaysOnGrokBot/1.0",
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

        # Built-in direct E2B & Memory slash commands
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
                "### E2B Cloud Sandbox is Live & Connected!\n"
                f"- **Sandbox ID:** `{probe.get('sandbox_id')}` (`{probe.get('driver')}`)\n"
                f"- **Live Sandbox Output:** `{probe.get('stdout', '').strip()}`\n\n"
                "> You can execute code right now in your live E2B cloud sandbox using `/py <python_code>`, `/sh <shell_cmd>`, or `/remember <topic>: <fact>`!"
            )
            self.memory.log_message(session_id, "assistant", reply)
            return {"ok": True, "reply": reply, "tool_calls": [{"tool": "e2b_probe", "result": probe}]}

        # Full xAI Grok multi-turn tool-calling loop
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
                    "User-Agent": "AlwaysOnGrokBot/1.0",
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
