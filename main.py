#!/usr/bin/env python3
"""
Entry point for the Always-On Grok + E2B Autonomous Bot.

Usage examples:
  python3 main.py --verify-e2b           # Verify live E2B cloud sandbox & run diagnostic probe
  python3 main.py --exec-python "print(2+2)"  # Execute Python inside the stateful E2B cloud sandbox
  python3 main.py --daemon               # Launch the 24/7 Always-On Daemon & Web Dashboard (port 8080)
  python3 main.py --chat                 # Interactive terminal chat & E2B command REPL
"""

import argparse
import json
import sys

from grok_bot.agent import GrokAgent
from grok_bot.config import BotConfig
from grok_bot.daemon import AlwaysOnDaemon
from grok_bot.e2b_manager import E2BSandboxManager
from grok_bot.memory import MemoryDaemon


def build_runtime():
    cfg = BotConfig.from_env()
    e2b = E2BSandboxManager(cfg)
    mem = MemoryDaemon(cfg)
    agent = GrokAgent(cfg, e2b, mem)
    return cfg, e2b, mem, agent


def main() -> int:
    parser = argparse.ArgumentParser(description="Always-On Grok + E2B Autonomous Bot")
    parser.add_argument(
        "--verify-e2b",
        action="store_true",
        help="Connect to E2B using E2B_API_KEY, verify cloud sandbox, and run a diagnostic probe.",
    )
    parser.add_argument(
        "--exec-python",
        type=str,
        default=None,
        help="Execute a Python snippet inside the stateful E2B sandbox.",
    )
    parser.add_argument(
        "--exec-bash",
        type=str,
        default=None,
        help="Execute a bash command inside the stateful E2B sandbox.",
    )
    parser.add_argument(
        "--kill-sandbox",
        action="store_true",
        help="Terminate the active E2B cloud sandbox microVM.",
    )
    parser.add_argument(
        "--daemon",
        action="store_true",
        help="Start the Always-On background daemon & Web Control Center on http://127.0.0.1:8080",
    )
    parser.add_argument(
        "--chat",
        action="store_true",
        help="Start an interactive CLI chat session with Grok + E2B.",
    )
    args = parser.parse_args()

    cfg, e2b, mem, agent = build_runtime()

    if args.kill_sandbox:
        res = e2b.kill()
        print(json.dumps(res, indent=2))
        return 0

    if args.verify_e2b:
        print("=== Always-On Grok + E2B Diagnostic Check ===")
        print(f"E2B API Key : {cfg.masked_e2b_key()}")
        print(f"xAI API Key : {cfg.masked_xai_key()}")
        print(f"Grok Model  : {cfg.xai_model} (reasoning={cfg.xai_reasoning_effort})")
        sb_info = e2b.ensure_sandbox()
        print("\n[1] E2B Sandbox Connection Status:")
        print(json.dumps(sb_info, indent=2))

        probe_code = (
            "import platform, sys, os, datetime\n"
            "print('Python:', sys.version.split()[0])\n"
            "print('Platform:', platform.platform())\n"
            "print('UTC Time:', datetime.datetime.now(datetime.timezone.utc).isoformat())\n"
            "print('Sandbox CWD:', os.getcwd())"
        )
        exec_info = e2b.run_python(probe_code)
        print("\n[2] Live Code Execution Probe:")
        print(json.dumps(exec_info, indent=2))

        mem_saved = mem.save_fact(
            "system_bootstrap",
            f"Verified E2B sandbox ({e2b.sandbox_id}) using driver {e2b.driver}.",
            source="verify_e2b",
        )
        print("\n[3] Persistent Memory Daemon Check:")
        print(json.dumps(mem_saved, indent=2))
        return 0 if sb_info.get("ok") else 1

    if args.exec_python is not None:
        res = e2b.run_python(args.exec_python)
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1

    if args.exec_bash is not None:
        res = e2b.run_bash(args.exec_bash)
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1

    if args.chat:
        print("=== Always-On Grok + E2B Interactive REPL ===")
        print("Commands: /py <code>, /sh <cmd>, /remember <topic>: <fact>, or ask Grok anything. Type 'exit' to quit.\n")
        while True:
            try:
                user_in = input("You > ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not user_in:
                continue
            if user_in.lower() in ("exit", "quit"):
                break
            resp = agent.chat(user_in, session_id="cli")
            print(f"\nGrok Bot >\n{resp.get('reply')}\n")
        return 0

    if args.daemon:
        e2b.ensure_sandbox()
        daemon = AlwaysOnDaemon(cfg, e2b, mem, agent)
        daemon.serve_forever()
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
