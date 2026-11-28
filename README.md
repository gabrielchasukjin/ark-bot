# Ark Bot — Always-On Autonomous Cloud Sandbox Agent (`ark-bot`)

A sleek, **Always-On Autonomous Agent** pairing frontier LLM reasoning with **E2B Cloud Firecracker Linux MicroVM Sandboxes (`e2b-code-interpreter`)**, a **Persistent SQLite + Markdown Memory Ledger**, and an editorial **`pi.website`-inspired Web Control Center**.

---

## Core Architecture

1. **Stateful E2B Cloud MicroVM Sandbox (`grok_bot/e2b_manager.py`)**
   - Automatically provisions or reconnects (`Sandbox.connect(sandbox_id)`) to a persistent E2B Linux Firecracker microVM using `E2B_API_KEY`.
   - Persists `sandbox_id` across restarts in `data/sandbox_state.json` so variables, datasets, and files inside `/home/user` survive across turns.
   - Runs an automated **120-second Heartbeat Keep-Alive Loop** (`sandbox.set_timeout(...)`) to keep the microVM warm while the daemon is active, plus explicit `--kill-sandbox` cleanup to prevent runaway cloud costs.

2. **Multi-Turn Autonomous Tool Loop (`grok_bot/agent.py`)**
   - Gives **Ark Bot** full autonomous tool control over:
     - `e2b_run_python` — Execute Python 3 code inside the E2B Linux cloud sandbox
     - `e2b_run_bash` — Run shell commands inside the E2B Linux cloud sandbox
     - `e2b_write_file` & `e2b_read_file` — Manage files inside `/home/user` on the E2B microVM
     - `memory_save_fact` & `memory_search` — Store and query long-term facts across sessions

3. **Secret-Scrubbed Memory Daemon (`grok_bot/memory.py` & `grok_bot/config.py`)**
   - Stores chat turns, project facts, and scheduled routines in SQLite (`data/grok_bot_memory.db`) and exports a human-readable snapshot to `data/MEMORY_SNAPSHOT.md`.
   - Automatically scrubs API keys (`e2b_*`, `sk-ant-*`, `xai-*`, `sk-*`) via regex guardrails before persisting to disk or logs.
   - `.env` is strictly excluded via `.gitignore` so zero API keys are ever committed to GitHub.

4. **Editorial Web Control Center (`grok_bot/daemon.py` & `index.html`)**
   - Styled after the clean, warm-paper editorial monograph aesthetic of `pi.website`.
   - Runs locally at `http://127.0.0.1:8080` and supports instant `/py <code>`, `/sh <cmd>`, and `/remember <topic>: <fact>` commands alongside natural-language tasks.

---

## Quick Start

```bash
# 1. Verify live E2B Cloud Linux MicroVM connection
.venv/bin/python main.py --verify-e2b

# 2. Start the 24/7 Ark Bot Daemon & Editorial Web Workspace (http://127.0.0.1:8080)
.venv/bin/python main.py --daemon
```
