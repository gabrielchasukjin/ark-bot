"""
Always-On Grok Agent Orchestrator.
Implements 2026 xAI Grok + E2B best practices:
1. Supports xAI's unified Responses API (`/v1/responses`) with built-in server-side
   `web_search` and `x_search` tools + `previous_response_id` state continuity.
2. Supports multi-turn Function Calling tool loops (`/v1/chat/completions`) wired to:
   - `e2b_run_python`: Executes Python code inside the live E2B cloud sandbox.
   - `e2b_run_bash`: Runs shell commands inside the live E2B cloud sandbox.
   - `e2b_write_file` / `e2b_read_file`: Manages durable artifacts inside the E2B microVM.
   - `memory_save_fact` / `memory_search`: Persists long-term facts across sessions.
3. Zero-dependency HTTPS client fallback (`urllib.request`) + OpenAI SDK support, plus an
   autonomous E2B sandbox command mode so you can run code immediately even before setting `XAI_API_KEY`.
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
            "description": "Execute Python 3 code inside the persistent E2B cloud microVM sandbox.",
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
            "description": "Execute a bash shell command inside the persistent E2B cloud sandbox.",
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
            "You are Always-On Grok Bot, a persistent autonomous AI agent powered by xAI Grok "
            "and paired with a stateful E2B Cloud Firecracker microVM sandbox.\n\n"
            "Core Operating Rules:\n"
            "1. Whenever a task involves calculation, data analysis, scraping, file creation, "
            "or system inspection, execute it in your E2B sandbox using `e2b_run_python` or `e2b_run_bash`.\n"
            "2. The E2B sandbox is stateful across turns—variables and files persist inside the microVM.\n"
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

    def live_search_via_responses_api(
        self, query: str, enable_web: bool = True, enable_x: bool = True
    ) -> Dict[str, Any]:
        """
        Calls xAI's `/v1/responses` endpoint with native server-side `web_search` and `x_search`
        plus `previous_response_id` state continuity.
        """
        if not self.config.xai_api_key:
            return {
                "ok": False,
                "error": "XAI_API_KEY is not configured in .env yet.",
            }
        tools: List[Dict[str, Any]] = []
        if enable_web:
            tools.append({"type": "web_search"})
        if enable_x:
            tools.append({"type": "x_search"})

        payload: Dict[str, Any] = {
            "model": self.config.xai_model,
            "input": query,
            "tools": tools,
        }
        if self.last_response_id:
            payload["previous_response_id"] = self.last_response_id

        req = urllib.request.Request(
            f"{self.config.xai_base_url.rstrip('/')}/responses",
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={
                "Authorization": f"Bearer {self.config.xai_api_key}",
                "Content-Type": "application/json",
                "User-Agent": "AlwaysOnGrokBot/1.0",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                self.last_response_id = data.get("id")
                output_text = data.get("output_text", "")
                if not output_text and "output" in data:
                    parts = []
                    for item in data["output"]:
                        for content in item.get("content", []):
                            if content.get("type") in ("output_text", "text"):
                                parts.append(content.get("text", ""))
                    output_text = "\n".join(parts)
                return {
                    "ok": True,
                    "response_id": self.last_response_id,
                    "output_text": output_text,
                }
        except Exception as e:
            return {"ok": False, "error": scrub_secrets(str(e))}

    def chat(
        self, user_message: str, session_id: str = "default", max_tool_rounds: int = 5
    ) -> Dict[str, Any]:
        """
        Main multi-turn agent loop:
        - Logs message to persistent SQLite memory.
        - Supports direct `/py <code>`, `/sh <cmd>`, and `/remember <topic>: <fact>` commands
          (which execute directly inside your live E2B sandbox even before `XAI_API_KEY` is added!).
        - When `XAI_API_KEY` is configured, runs a multi-turn Grok tool-calling loop with E2B execution.
        """
        self.memory.log_message(session_id, "user", user_message)
        stripped = user_message.strip()

        # Built-in direct E2B & Memory slash commands (work with or without XAI_API_KEY)
        if stripped.startswith("/py "):
            code = stripped[4:].strip()
            exec_res = self.e2b.run_python(code)
            reply = (
                f"**Executed Python in E2B Sandbox (`{exec_res.get('sandbox_id')}` via `{exec_res.get('driver')}`):**\n"
                f"```text\n{exec_res.get('stdout') or exec_res.get('stderr') or exec_res.get('error') or '(no output)'}\n```"
            )
            self.memory.log_message(session_id, "assistant", reply)
            return {"ok": True, "reply": reply, "tool_calls": [{"tool": "e2b_run_python", "result": exec_res}]}

        if stripped.startswith("/sh "):
            cmd = stripped[4:].strip()
            exec_res = self.e2b.run_bash(cmd)
            reply = (
                f"**Executed Bash in E2B Sandbox (`{exec_res.get('sandbox_id')}`):**\n"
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

        # If XAI_API_KEY is not yet set in .env, run an interactive E2B live probe to prove E2B works!
        if not self.config.xai_api_key:
            probe = self.e2b.run_python(
                "import platform, sys, os\n"
                "print(f'E2B Sandbox Python {sys.version.split()[0]} on {platform.platform()}')\n"
                "print(f'Working dir: {os.getcwd()}')"
            )
            reply = (
                "### E2B Cloud Sandbox is Live & Connected!\n"
                f"- **Sandbox ID:** `{probe.get('sandbox_id')}` (`{probe.get('driver')}`)\n"
                f"- **Live Sandbox Output:** `{probe.get('stdout', '').strip()}`\n\n"
                "> **Next Step to Enable Full Grok LLM Reasoning:** Add your `XAI_API_KEY=xai-...` to `.env`.\n"
                "> Meanwhile, you can execute code right now in your live E2B cloud sandbox using `/py <python_code>`, `/sh <shell_cmd>`, or `/remember <topic>: <fact>`!"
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
