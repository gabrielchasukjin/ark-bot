# Always-On Grok + E2B Autonomous Bot (`always-on-grok-bot`)

A production-grade, **Always-On Autonomous Agent** combining **xAI Grok (`grok-4.7` / `grok-4`)** with **E2B Cloud Firecracker MicroVM Sandboxes (`e2b-code-interpreter`)** and a **Persistent SQLite + Markdown Memory Daemon**.

---

## Key Architecture & 2026 Best Practices Implemented

1. **Stateful E2B Cloud MicroVM Sandbox (`grok_bot/e2b_manager.py`)**
   - Automatically provisions or reconnects (`Sandbox.connect(sandbox_id)`) to a persistent E2B Firecracker microVM using `E2B_API_KEY`.
   - Persists `sandbox_id` across restarts in `data/sandbox_state.json` so variables, datasets, and files inside the cloud sandbox survive across turns.
   - Runs an automated **Heartbeat Keep-Alive Loop** (`sandbox.set_timeout(...)`) to keep the microVM warm while the daemon is active, plus explicit `--kill-sandbox` cleanup to prevent runaway cloud costs.
   - Includes a zero-dependency **E2B REST API driver (`https://api.e2b.dev`)** so sandbox provisioning works even before installing pip packages.

2. **xAI Grok Tool Loop & Unified Responses API (`grok_bot/agent.py`)**
   - Supports xAI's `/v1/responses` endpoint with native server-side **`web_search`** and **`x_search`** tools plus **`previous_response_id`** stateful reasoning continuity.
   - Implements a multi-turn function-calling tool loop (`/v1/chat/completions`) giving Grok full control over:
     - `e2b_run_python` — Execute Python 3 code inside the E2B cloud sandbox
     - `e2b_run_bash` — Run shell commands inside the E2B cloud sandbox
     - `e2b_write_file` & `e2b_read_file` — Manage files inside the E2B sandbox
     - `memory_save_fact` & `memory_search` — Store and query long-term facts across sessions

3. **Background Memory Daemon & Secret Scrubbing (`grok_bot/memory.py`)**
   - Stores chat turns, macro-level project facts, and scheduled background routines in SQLite (`data/grok_bot_memory.db`) and exports a human-readable snapshot to `data/MEMORY_SNAPSHOT.md`.
   - Automatically scrubs API keys (`e2b_*`, `xai-*`, `sk-*`) via regex guardrails before persisting to disk or injecting into prompts.

4. **24/7 Daemon & Real-Time Web Control Center (`grok_bot/daemon.py`)**
   - Hosts a zero-dependency dark-mode Web Dashboard and REST API at `http://127.0.0.1:8080`.
   - Supports direct slash commands (`/py <code>`, `/sh <cmd>`, `/remember <topic>: <fact>`) that execute immediately inside your live E2B cloud sandbox even before `XAI_API_KEY` is added.

---

## Quick Start

### 1. Configure `.env`
Your `.env` file is already configured locally (and strictly excluded from Git via `.gitignore`). To add your xAI Grok API key alongside your E2B API key, edit `.env`:

```ini
E2B_API_KEY=e2b_your_e2b_api_key_here
XAI_API_KEY=xai_your_xai_grok_api_key_here
XAI_MODEL=grok-4.7
```

*(Optional)* Install the full Python SDKs in a virtual environment:
```bash
pip install -r requirements.txt
```

### 2. Verify Live E2B Cloud Sandbox Connection
```bash
python3 main.py --verify-e2b
```

### 3. Execute Python or Bash Directly in Your E2B Cloud Sandbox
```bash
python3 main.py --exec-python "import math; print([math.factorial(n) for n in range(6)])"
```

### 4. Launch the 24/7 Always-On Daemon & Web Dashboard
```bash
python3 main.py --daemon
```
Then open **`http://127.0.0.1:8080`** in your browser (or run `python3 main.py --chat` for the terminal REPL).
