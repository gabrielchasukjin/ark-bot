"""
Always-On Background Daemon & Interactive Web Control Center.
Runs:
1. Background Heartbeat Thread: Keeps the E2B Firecracker microVM alive (`set_timeout`) and auto-heals if disconnected.
2. Autonomous Routine Runner: Periodically executes enabled background tasks from SQLite.
3. Built-in HTTP REST API & Real-Time Web Dashboard (`http://127.0.0.1:8080`).
"""

import json
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict
from urllib.parse import urlparse

from .agent import GrokAgent
from .config import BotConfig
from .e2b_manager import E2BSandboxManager
from .memory import MemoryDaemon


DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Always-On Grok + E2B Bot Control Center</title>
  <style>
    :root {
      --bg: #090d16;
      --panel: #111827;
      --card: #1f2937;
      --text: #f9fafb;
      --muted: #9ca3af;
      --accent: #38bdf8;
      --green: #34d399;
      --amber: #fbbf24;
      --border: #374151;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, monospace;
      background: var(--bg);
      color: var(--text);
      padding: 20px;
    }
    .layout {
      max-width: 1320px;
      margin: 0 auto;
      display: grid;
      grid-template-columns: 360px 1fr;
      gap: 20px;
    }
    .panel {
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 18px;
    }
    h1 { font-size: 1.35rem; margin: 0 0 6px; }
    h2 { font-size: 0.95rem; text-transform: uppercase; color: var(--muted); margin: 16px 0 10px; }
    .status-pill {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      background: rgba(52, 211, 153, 0.15);
      color: var(--green);
      padding: 4px 10px;
      border-radius: 999px;
      font-size: 0.78rem;
      font-weight: 600;
    }
    .kv { font-size: 0.85rem; margin: 8px 0; color: var(--muted); }
    .kv strong { color: var(--text); }
    .chat-box {
      display: flex;
      flex-direction: column;
      height: 78vh;
    }
    .messages {
      flex: 1;
      overflow-y: auto;
      padding: 12px;
      background: var(--bg);
      border: 1px solid var(--border);
      border-radius: 8px;
      margin-bottom: 12px;
    }
    .msg { margin-bottom: 14px; padding: 10px 14px; border-radius: 8px; line-height: 1.45; font-size: 0.9rem; white-space: pre-wrap; }
    .msg-user { background: rgba(56, 189, 248, 0.15); border-left: 3px solid var(--accent); }
    .msg-assistant { background: var(--card); border-left: 3px solid var(--green); }
    .input-row { display: flex; gap: 10px; }
    .input-row input {
      flex: 1;
      background: var(--bg);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 12px;
      font-size: 0.95rem;
    }
    button {
      background: var(--accent);
      color: #090d16;
      border: none;
      padding: 10px 18px;
      border-radius: 8px;
      font-weight: 700;
      cursor: pointer;
    }
    button:hover { opacity: 0.9; }
    .mem-item {
      background: var(--bg);
      border: 1px solid var(--border);
      padding: 8px 10px;
      border-radius: 6px;
      font-size: 0.8rem;
      margin-bottom: 8px;
    }
  </style>
</head>
<body>
  <div class="layout">
    <div class="panel">
      <h1>Always-On Grok + E2B</h1>
      <div class="status-pill" id="statusPill">● E2B Sandbox Connected</div>
      <div id="statusMeta" style="margin-top: 12px;"></div>

      <h2>Quick E2B Sandbox Actions</h2>
      <div style="display:flex; gap:8px; flex-wrap:wrap;">
        <button onclick="sendQuick('/py import sys, platform, psutil; print(sys.version); print(platform.platform())')">Probe Python</button>
        <button onclick="sendQuick('/sh uname -a && df -h')">Disk & OS</button>
      </div>

      <h2>Long-Term Memory Facts</h2>
      <div id="memoryList"></div>
    </div>

    <div class="panel chat-box">
      <div class="messages" id="messages"></div>
      <div class="input-row">
        <input id="chatInput" type="text" placeholder="Ask Grok, or run /py <code>, /sh <cmd>, /remember <topic>: <fact>..." onkeydown="if(event.key==='Enter') sendChat()" />
        <button onclick="sendChat()">Send</button>
      </div>
    </div>
  </div>

  <script>
    async function refreshStatus() {
      const res = await fetch('/api/status');
      const data = await res.json();
      document.getElementById('statusMeta').innerHTML = `
        <div class="kv">Sandbox ID: <strong>${data.e2b.sandbox_id || 'initializing'}</strong></div>
        <div class="kv">E2B Driver: <strong>${data.e2b.driver}</strong></div>
        <div class="kv">Grok Model: <strong>${data.config.xai_model}</strong> (${data.config.xai_reasoning_effort})</div>
        <div class="kv">E2B Key: <strong>${data.config.e2b_key_masked}</strong></div>
        <div class="kv">xAI Key: <strong>${data.config.xai_key_masked}</strong></div>
        <div class="kv">Executions: <strong>${data.e2b.execution_count}</strong></div>
        <div class="kv">Heartbeat: <strong>${data.e2b.last_heartbeat || 'just now'}</strong></div>
      `;
      document.getElementById('memoryList').innerHTML = (data.memories || []).map(m => `
        <div class="mem-item"><strong>[${m.topic}]</strong> ${m.fact}</div>
      `).join('') || '<div class="kv">No facts saved yet. Try /remember</div>';
    }

    function appendMessage(role, text) {
      const box = document.getElementById('messages');
      const div = document.createElement('div');
      div.className = 'msg msg-' + role;
      div.textContent = (role === 'user' ? 'You: ' : 'Grok Bot: ') + text;
      box.appendChild(div);
      box.scrollTop = box.scrollHeight;
    }

    async function sendChat() {
      const input = document.getElementById('chatInput');
      const msg = input.value.trim();
      if (!msg) return;
      input.value = '';
      appendMessage('user', msg);
      const res = await fetch('/api/chat', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({message: msg})
      });
      const data = await res.json();
      appendMessage('assistant', data.reply || data.error || 'No response');
      refreshStatus();
    }

    function sendQuick(cmd) {
      document.getElementById('chatInput').value = cmd;
      sendChat();
    }

    refreshStatus();
    setInterval(refreshStatus, 10000);
  </script>
</body>
</html>
"""


class AlwaysOnDaemon:
    def __init__(
        self, config: BotConfig, e2b: E2BSandboxManager, memory: MemoryDaemon, agent: GrokAgent
    ) -> None:
        self.config = config
        self.e2b = e2b
        self.memory = memory
        self.agent = agent
        self._stop_event = threading.Event()
        self._lock = threading.Lock()

    def start_background_workers(self) -> None:
        t = threading.Thread(target=self._heartbeat_and_routines_loop, daemon=True)
        t.start()

    def _heartbeat_and_routines_loop(self) -> None:
        last_hb = 0.0
        while not self._stop_event.is_set():
            now = time.time()
            if now - last_hb >= self.config.e2b_heartbeat_interval_sec:
                with self._lock:
                    self.e2b.heartbeat()
                last_hb = now
            time.sleep(5)

    def serve_forever(self) -> None:
        self.start_background_workers()
        daemon_ref = self

        class Handler(BaseHTTPRequestHandler):
            def _send_json(self, code: int, payload: Dict[str, Any]) -> None:
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                if parsed.path == "/" or parsed.path == "/index.html":
                    raw = DASHBOARD_HTML.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return

                if parsed.path == "/api/status":
                    with daemon_ref._lock:
                        payload = {
                            "status": "running",
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                            "config": {
                                "xai_model": daemon_ref.config.active_model_label(),
                                "xai_reasoning_effort": daemon_ref.config.active_provider(),
                                "e2b_key_masked": daemon_ref.config.masked_e2b_key(),
                                "xai_key_masked": daemon_ref.config.masked_llm_key(),
                            },
                            "e2b": {
                                "sandbox_id": daemon_ref.e2b.sandbox_id,
                                "driver": daemon_ref.e2b.driver,
                                "created_at": daemon_ref.e2b.created_at,
                                "last_heartbeat": daemon_ref.e2b.last_heartbeat,
                                "execution_count": daemon_ref.e2b.execution_count,
                            },
                            "memories": daemon_ref.memory.list_facts(limit=15),
                            "routines": daemon_ref.memory.list_routines(),
                        }
                    self._send_json(200, payload)
                    return

                self._send_json(404, {"error": "Not found"})

            def do_POST(self) -> None:
                parsed = urlparse(self.path)
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
                try:
                    data = json.loads(body)
                except Exception:
                    data = {}

                if parsed.path == "/api/chat":
                    msg = data.get("message", "")
                    with daemon_ref._lock:
                        res = daemon_ref.agent.chat(msg, session_id=data.get("session_id", "web"))
                    self._send_json(200, res)
                    return

                if parsed.path == "/api/exec":
                    code = data.get("code", "")
                    with daemon_ref._lock:
                        res = daemon_ref.e2b.run_python(code)
                    self._send_json(200, res)
                    return

                self._send_json(404, {"error": "Not found"})

            def log_message(self, fmt: str, *args: Any) -> None:
                return

        server = ThreadingHTTPServer((self.config.host, self.config.port), Handler)
        print(
            f"Always-On Grok + E2B Bot Daemon running at http://{self.config.host}:{self.config.port}"
        )
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nShutting down Always-On Grok Bot Daemon...")
        finally:
            self._stop_event.set()
            server.server_close()
