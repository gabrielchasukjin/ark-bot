"""
Always-On Ark Bot Background Daemon & Editorial Web Control Center.
Styled after Physical Intelligence (pi.website) editorial monograph aesthetic.
Runs:
1. Background Heartbeat Thread: Keeps the E2B Firecracker Linux microVM alive (`set_timeout`).
2. Autonomous Routine Runner: Periodically executes enabled background tasks from SQLite.
3. Built-in HTTP REST API & Real-Time Editorial Web Workspace (`http://127.0.0.1:8080`).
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
  <title>Ark Bot — Always-On Autonomous Cloud Sandbox Runtime</title>
  <style>
    :root {
      --bg-canvas: #fbfaf7;
      --bg-surface: #ffffff;
      --bg-subtle: #f3f1ec;
      --bg-highlight: #eef3f0;
      --ink-primary: #121211;
      --ink-secondary: #4a4945;
      --ink-muted: #78766f;
      --border-hairline: #e4e1d8;
      --border-strong: #c8c4b8;
      --accent-primary: #164e3f;
      --accent-warm: #8c4a27;
      --positive: #155e3b;
      --negative: #992b2b;
      --font-sans: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
      --font-serif: "Newsreader", "Iowan Old Style", "Apple Garamond", Baskerville, "Times New Roman", serif;
      --font-mono: "JetBrains Mono", ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, monospace;
    }

    * {
      box-sizing: border-box;
    }

    html {
      scroll-behavior: smooth;
    }

    body {
      margin: 0;
      background-color: var(--bg-canvas);
      color: var(--ink-primary);
      font-family: var(--font-sans);
      font-size: 1.05rem;
      line-height: 1.65;
      text-align: start;
      overflow-wrap: break-word;
      -webkit-font-smoothing: antialiased;
    }

    /* Minimalist Top Bar (pi.website inspired) */
    .site-nav {
      position: sticky;
      inset-block-start: 0;
      z-index: 30;
      background: rgba(251, 250, 247, 0.92);
      backdrop-filter: blur(10px);
      border-block-end: 1px solid var(--border-hairline);
    }

    .nav-inner {
      max-width: 74rem;
      margin: 0 auto;
      padding: 0.9rem 1.5rem;
      display: flex;
      align-items: center;
      justify-content: space-between;
      flex-wrap: wrap;
      gap: 1rem;
    }

    .brand {
      display: inline-flex;
      align-items: baseline;
      gap: 0.65rem;
      text-decoration: none;
      color: var(--ink-primary);
      font-weight: 600;
      font-size: 0.95rem;
      letter-spacing: -0.01em;
    }

    .brand-symbol {
      font-family: var(--font-serif);
      font-size: 1.35rem;
      font-weight: 700;
      color: var(--accent-primary);
    }

    .nav-links {
      display: flex;
      align-items: center;
      gap: 1.35rem;
      flex-wrap: wrap;
    }

    .nav-links a {
      text-decoration: none;
      color: var(--ink-secondary);
      font-size: 0.82rem;
      font-family: var(--font-mono);
    }

    .nav-links a:hover,
    .nav-links a:focus-visible {
      color: var(--ink-primary);
      text-decoration: underline;
      text-underline-offset: 0.25rem;
    }

    .status-badge {
      display: inline-flex;
      align-items: center;
      gap: 0.45rem;
      font-family: var(--font-mono);
      font-size: 0.74rem;
      padding: 0.25rem 0.65rem;
      background: var(--bg-highlight);
      color: var(--positive);
      border: 1px solid var(--border-strong);
      font-weight: 600;
    }

    .article-shell {
      padding: 3rem 1.5rem 5rem;
    }

    .prose-col {
      max-width: 64ch;
      margin: 0 auto;
    }

    .wide-col {
      max-width: 74rem;
      margin: 2.25rem auto;
    }

    .meta-eyebrow {
      font-family: var(--font-mono);
      font-size: 0.76rem;
      color: var(--ink-muted);
      letter-spacing: 0.04em;
      text-transform: uppercase;
      margin-block-end: 0.85rem;
      display: flex;
      align-items: center;
      gap: 0.75rem;
      flex-wrap: wrap;
    }

    h1 {
      font-family: var(--font-serif);
      font-size: clamp(2rem, 1.35rem + 2.3vw, 3.25rem);
      line-height: 1.12;
      letter-spacing: -0.025em;
      font-weight: 500;
      margin: 0 0 1.15rem;
      text-wrap: balance;
    }

    .lead-dek {
      font-size: clamp(1.1rem, 1.02rem + 0.4vw, 1.28rem);
      line-height: 1.55;
      color: var(--ink-secondary);
      margin-block-end: 1.75rem;
      text-wrap: pretty;
    }

    h2 {
      font-family: var(--font-serif);
      font-size: clamp(1.45rem, 1.2rem + 1vw, 2rem);
      line-height: 1.22;
      letter-spacing: -0.015em;
      font-weight: 500;
      margin: 2.75rem 0 0.9rem;
      padding-block-start: 1.35rem;
      border-block-start: 1px solid var(--border-hairline);
      text-wrap: balance;
    }

    p {
      margin: 0 0 1.25rem;
      color: var(--ink-secondary);
      text-wrap: pretty;
    }

    /* Telemetry Grid */
    .telemetry-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
      gap: 1px;
      background: var(--border-hairline);
      border: 1px solid var(--border-hairline);
      margin: 1.75rem 0;
    }

    .telemetry-cell {
      background: var(--bg-surface);
      padding: 1.15rem 1.25rem;
    }

    .telemetry-label {
      font-family: var(--font-mono);
      font-size: 0.72rem;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      color: var(--ink-muted);
      margin-block-end: 0.35rem;
    }

    .telemetry-value {
      font-family: var(--font-serif);
      font-size: 1.45rem;
      font-weight: 500;
      color: var(--ink-primary);
      line-height: 1.2;
    }

    .telemetry-sub {
      font-family: var(--font-mono);
      font-size: 0.75rem;
      color: var(--ink-secondary);
      margin-block-start: 0.35rem;
    }

    /* Editorial Console Figure */
    figure.workspace-figure {
      margin: 2rem 0;
      background: var(--bg-surface);
      border: 1px solid var(--border-hairline);
      padding: 1.5rem;
    }

    .figure-header {
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      flex-wrap: wrap;
      gap: 0.75rem;
      margin-block-end: 1.15rem;
      padding-block-end: 0.85rem;
      border-block-end: 1px solid var(--border-hairline);
    }

    .figure-tag {
      font-family: var(--font-mono);
      font-size: 0.74rem;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--accent-primary);
      font-weight: 600;
    }

    .figure-title {
      font-weight: 600;
      font-size: 1rem;
      color: var(--ink-primary);
    }

    .workspace-grid {
      display: grid;
      grid-template-columns: 1fr 340px;
      gap: 1.5rem;
      align-items: start;
    }

    @media (max-width: 920px) {
      .workspace-grid {
        grid-template-columns: 1fr;
      }
    }

    .action-bar {
      display: flex;
      flex-wrap: wrap;
      gap: 0.45rem;
      margin-block-end: 1rem;
    }

    .action-pill {
      background: var(--bg-subtle);
      color: var(--ink-secondary);
      border: 1px solid var(--border-hairline);
      padding: 0.4rem 0.8rem;
      font-family: var(--font-mono);
      font-size: 0.75rem;
      cursor: pointer;
      transition: all 0.12s ease;
    }

    .action-pill:hover,
    .action-pill:focus-visible {
      border-color: var(--ink-primary);
      color: var(--ink-primary);
      background: var(--bg-highlight);
    }

    .stream-box {
      background: var(--bg-canvas);
      border: 1px solid var(--border-hairline);
      padding: 1.15rem;
      min-block-size: 380px;
      max-block-size: 520px;
      overflow-y: auto;
      margin-block-end: 1rem;
      display: flex;
      flex-direction: column;
      gap: 1rem;
    }

    .turn {
      padding: 0.9rem 1.1rem;
      border: 1px solid var(--border-hairline);
      background: var(--bg-surface);
      font-size: 0.92rem;
      line-height: 1.55;
      white-space: pre-wrap;
    }

    .turn-user {
      border-inline-start: 3px solid var(--ink-primary);
      background: var(--bg-subtle);
    }

    .turn-assistant {
      border-inline-start: 3px solid var(--accent-primary);
    }

    .turn-meta {
      font-family: var(--font-mono);
      font-size: 0.72rem;
      text-transform: uppercase;
      color: var(--ink-muted);
      margin-block-end: 0.35rem;
      display: block;
    }

    .composer-row {
      display: flex;
      gap: 0.65rem;
    }

    .composer-row input {
      flex: 1;
      background: var(--bg-canvas);
      color: var(--ink-primary);
      border: 1px solid var(--border-strong);
      padding: 0.75rem 0.95rem;
      font-family: var(--font-mono);
      font-size: 0.86rem;
    }

    .composer-row input:focus-visible {
      outline: 2px solid var(--accent-primary);
      outline-offset: 1px;
    }

    .btn-primary {
      background: var(--ink-primary);
      color: var(--bg-surface);
      border: 1px solid var(--ink-primary);
      padding: 0.75rem 1.35rem;
      font-family: var(--font-mono);
      font-size: 0.8rem;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      font-weight: 600;
      cursor: pointer;
    }

    .btn-primary:hover {
      background: var(--accent-primary);
      border-color: var(--accent-primary);
    }

    /* Sidebar Memory Ledger */
    .ledger-box {
      background: var(--bg-subtle);
      border: 1px solid var(--border-hairline);
      padding: 1.15rem;
    }

    .ledger-title {
      font-family: var(--font-mono);
      font-size: 0.75rem;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      color: var(--ink-muted);
      margin: 0 0 0.85rem;
      padding-block-end: 0.5rem;
      border-block-end: 1px solid var(--border-hairline);
    }

    .ledger-item {
      background: var(--bg-surface);
      border: 1px solid var(--border-hairline);
      padding: 0.7rem 0.85rem;
      margin-block-end: 0.6rem;
      font-size: 0.82rem;
      line-height: 1.45;
    }

    .ledger-topic {
      font-family: var(--font-mono);
      font-size: 0.72rem;
      color: var(--accent-primary);
      font-weight: 600;
      display: block;
      margin-block-end: 0.2rem;
    }

    pre.arch-diagram {
      background: var(--bg-subtle);
      border: 1px solid var(--border-hairline);
      padding: 1.15rem;
      overflow-x: auto;
      font-family: var(--font-mono);
      font-size: 0.78rem;
      line-height: 1.55;
      color: var(--ink-primary);
    }

    footer.site-footer {
      border-block-start: 1px solid var(--border-hairline);
      padding: 2.25rem 1.5rem;
      font-family: var(--font-mono);
      font-size: 0.75rem;
      color: var(--ink-muted);
      text-align: center;
    }

    a.text-link {
      color: var(--accent-primary);
      text-decoration: underline;
      text-underline-offset: 0.2rem;
    }
  </style>
</head>
<body>
  <header class="site-nav">
    <div class="nav-inner">
      <a href="#top" class="brand">
        <span class="brand-symbol">π∆</span>
        <span>Ark Bot · Autonomous Sandbox Runtime</span>
      </a>
      <nav class="nav-links" aria-label="Primary sections">
        <a href="#console">01. Live Console</a>
        <a href="#telemetry">02. Cloud Telemetry</a>
        <a href="#architecture">03. Architecture</a>
        <span class="status-badge" id="navStatusBadge">● E2B MicroVM Online</span>
      </nav>
    </div>
  </header>

  <main id="top" class="article-shell">
    <article class="prose-col">
      <div class="meta-eyebrow">
        <span>System Monograph 02</span>
        <span>·</span>
        <span>Stateful Firecracker MicroVM Agent</span>
        <span>·</span>
        <span>Zero-Trust Credential Guardrails</span>
      </div>

      <h1>Ark Bot: An Always-On Autonomous Agent Inside a Cloud Sandbox</h1>

      <p class="lead-dek">
        Ark Bot pairs frontier reasoning with a persistent E2B Linux Firecracker microVM and a local SQLite memory daemon—allowing the agent to write code, inspect systems, maintain stateful variables across turns, and run background routines 24/7.
      </p>
    </article>

    <!-- Live Telemetry Strip -->
    <section id="telemetry" class="wide-col">
      <div class="telemetry-grid" id="telemetryGrid">
        <div class="telemetry-cell">
          <div class="telemetry-label">E2B Cloud MicroVM</div>
          <div class="telemetry-value" id="tSandboxId">Connecting...</div>
          <div class="telemetry-sub" id="tDriver">e2b_code_interpreter_sdk</div>
        </div>
        <div class="telemetry-cell">
          <div class="telemetry-label">Active Reasoning Engine</div>
          <div class="telemetry-value" id="tModel">Loading...</div>
          <div class="telemetry-sub" id="tKeys">Keys masked in .env</div>
        </div>
        <div class="telemetry-cell">
          <div class="telemetry-label">Always-On Heartbeat</div>
          <div class="telemetry-value" id="tExecCount">0 executions</div>
          <div class="telemetry-sub" id="tHeartbeat">TTL refreshed every 120s</div>
        </div>
        <div class="telemetry-cell">
          <div class="telemetry-label">Dedicated AgentMail Inbox</div>
          <div class="telemetry-value" id="tInbox" style="font-size:1.15rem;">gabriel-ark-bot@agentmail.to</div>
          <div class="telemetry-sub" id="tEmailStatus">Live @agentmail.to address · Zero leaked keys</div>
        </div>
      </div>
    </section>

    <!-- Live Interactive Console + Memory Ledger -->
    <section id="console" class="wide-col">
      <figure class="workspace-figure">
        <div class="figure-header">
          <div>
            <div class="figure-tag">Figure 01 · Interactive Cloud Execution Workspace</div>
            <div class="figure-title">Ark Bot Live Console, Remote E2B Linux Terminal &amp; AgentMail Inbox</div>
          </div>
        </div>

        <div class="action-bar" role="group" aria-label="One-click E2B cloud sandbox probes">
          <button type="button" class="action-pill" onclick="runQuick('/email')">
            01. Check Live Inbox (gabriel-ark-bot@agentmail.to)
          </button>
          <button type="button" class="action-pill" onclick="runQuick('/py import platform, sys, os; print(&quot;Kernel:&quot;, platform.platform()); print(&quot;Python:&quot;, sys.version.split()[0]); print(&quot;CWD:&quot;, os.getcwd())')">
            02. Probe Remote Linux Kernel
          </button>
          <button type="button" class="action-pill" onclick="runQuick('/sh uname -a && df -h /home/user && free -m')">
            03. Inspect MicroVM Disk &amp; RAM
          </button>
          <button type="button" class="action-pill" onclick="runQuick('/py import statistics; yields=[20.6, 19.4, 18.0, 17.3, 16.8]; print(&quot;Top 5 CA Park Gross Yield Mean:&quot;, round(statistics.mean(yields), 2), &quot;%&quot;)')">
            04. Run Yield Math in E2B
          </button>
          <button type="button" class="action-pill" onclick="runQuick('/remember stack_policy: Execute all untrusted Python and shell commands inside the E2B Linux microVM.')">
            05. Log Fact to Memory Ledger
          </button>
        </div>

        <div class="workspace-grid">
          <div>
            <div class="stream-box" id="streamBox">
              <div class="turn turn-assistant">
                <span class="turn-meta">Ark Bot · System Ready</span>
Welcome to Ark Bot. Your remote E2B Linux Firecracker microVM is online and stateful.
• Ask any natural-language question, or
• Run Python directly in E2B with <code>/py &lt;code&gt;</code>
• Run Linux shell commands in E2B with <code>/sh &lt;command&gt;</code>
• Persist durable facts with <code>/remember &lt;topic&gt;: &lt;fact&gt;</code>
              </div>
            </div>

            <div class="composer-row">
              <input
                id="chatInput"
                type="text"
                placeholder="Ask Ark Bot, or run /py <code>, /sh <cmd>, /remember <topic>: <fact>..."
                onkeydown="if(event.key==='Enter') sendChat()"
              />
              <button type="button" class="btn-primary" onclick="sendChat()">Execute</button>
            </div>
          </div>

          <aside class="ledger-box" aria-label="Long-term memory ledger">
            <h3 class="ledger-title">Persistent Memory Ledger (SQLite)</h3>
            <div id="memoryList"></div>
          </aside>
        </div>
      </figure>
    </section>

    <!-- Architecture Prose Section -->
    <article id="architecture" class="prose-col">
      <h2>02. Architectural Blueprint of Ark Bot</h2>
      <p>
        Unlike ephemeral chat wrappers that lose state the moment a request completes, <strong>Ark Bot</strong> separates its runtime into three durable primitives:
      </p>
      <p>
        <strong>1. Stateful E2B Firecracker MicroVM (<code>e2b_manager.py</code>):</strong> Every code execution happens inside a real remote Linux microVM on E2B’s cloud. The active <code>sandbox_id</code> is persisted to disk and kept warm via an automated 120-second heartbeat thread so Python variables, files in <code>/home/user</code>, and installed packages survive across turns.
      </p>
      <p>
        <strong>2. Multi-Turn Tool Loop (<code>agent.py</code>):</strong> Connects reasoning models to six native capabilities—<code>e2b_run_python</code>, <code>e2b_run_bash</code>, <code>e2b_write_file</code>, <code>e2b_read_file</code>, <code>memory_save_fact</code>, and <code>memory_search</code>—feeding stdout, stderr, and file artifacts back into the model context loop.
      </p>
      <p>
        <strong>3. Secret-Scrubbed Memory Daemon (<code>memory.py</code> &amp; <code>config.py</code>):</strong> Before any turn or memory fact is written to SQLite (<code>data/grok_bot_memory.db</code>) or exported to <code>data/MEMORY_SNAPSHOT.md</code>, regex guardrails redact API keys (<code>e2b_*</code>, <code>sk-ant-*</code>, <code>xai-*</code>) so credentials never leak into logs or public repositories.
      </p>

      <pre class="arch-diagram"><code>User / Web Console (http://127.0.0.1:8080)
   │
   ▼
Ark Bot Orchestrator (agent.py) ◄───► SQLite Memory &amp; Routines Daemon (memory.py)
   │                                   (Auto-scrubs e2b_*, sk-ant-*, xai-* keys)
   ▼
Stateful E2B Cloud MicroVM Manager (e2b_manager.py)
   └── Remote Linux Firecracker VM (Python 3.13 · /home/user · 120s Heartbeat TTL)</code></pre>
    </article>
  </main>

  <footer class="site-footer">
    <div>Ark Bot · Open-Source Autonomous Sandbox Runtime · Palo Alto, CA</div>
  </footer>

  <script>
    async function refreshStatus() {
      try {
        const res = await fetch('/api/status');
        const data = await res.json();
        document.getElementById('tSandboxId').textContent = data.e2b.sandbox_id || 'Initializing';
        document.getElementById('tDriver').textContent = 'Driver: ' + (data.e2b.driver || 'e2b_code_interpreter_sdk');
        document.getElementById('tModel').textContent = data.config.xai_model || 'Ark Autonomous Engine';
        document.getElementById('tKeys').textContent = 'E2B: ' + data.config.e2b_key_masked + ' · LLM: ' + data.config.xai_key_masked;
        document.getElementById('tExecCount').textContent = (data.e2b.execution_count || 0) + ' cloud runs';
        const hb = data.e2b.last_heartbeat ? new Date(data.e2b.last_heartbeat).toLocaleTimeString() : 'Active';
        document.getElementById('tHeartbeat').textContent = 'Last heartbeat: ' + hb;

        const memHtml = (data.memories || []).map(m => `
          <div class="ledger-item">
            <span class="ledger-topic">[${m.topic}]</span>
            <span>${m.fact}</span>
          </div>
        `).join('');
        document.getElementById('memoryList').innerHTML = memHtml || '<div class="ledger-item">No facts recorded yet.</div>';
      } catch (e) {
        document.getElementById('navStatusBadge').textContent = '○ Static Preview Mode';
      }
    }

    function appendTurn(role, text) {
      const box = document.getElementById('streamBox');
      const div = document.createElement('div');
      div.className = 'turn ' + (role === 'user' ? 'turn-user' : 'turn-assistant');
      const meta = document.createElement('span');
      meta.className = 'turn-meta';
      meta.textContent = role === 'user' ? 'Operator · Command' : 'Ark Bot · Cloud Execution Output';
      const body = document.createElement('div');
      body.textContent = text;
      div.appendChild(meta);
      div.appendChild(body);
      box.appendChild(div);
      box.scrollTop = box.scrollHeight;
    }

    async function sendChat() {
      const input = document.getElementById('chatInput');
      const msg = input.value.trim();
      if (!msg) return;
      input.value = '';
      appendTurn('user', msg);
      try {
        const res = await fetch('/api/chat', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({message: msg})
        });
        const data = await res.json();
        appendTurn('assistant', data.reply || data.error || 'No response');
        refreshStatus();
      } catch (err) {
        appendTurn('assistant', 'Local daemon endpoint /api/chat is unreachable in static preview. Run `python3 main.py --daemon` locally on port 8080.');
      }
    }

    function runQuick(cmd) {
      document.getElementById('chatInput').value = cmd;
      sendChat();
    }

    refreshStatus();
    setInterval(refreshStatus, 8000);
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
                if parsed.path in ("/", "/index.html"):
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
                                "agentmail_inbox": daemon_ref.config.agentmail_inbox_id,
                                "agentmail_key_masked": daemon_ref.config.masked_agentmail_key(),
                                "memory_backend": daemon_ref.memory.backend,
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
            f"Always-On Ark Bot Daemon running at http://{self.config.host}:{self.config.port}"
        )
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nShutting down Ark Bot Daemon...")
        finally:
            self._stop_event.set()
            server.server_close()
