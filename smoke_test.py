#!/usr/bin/env python3
"""Ark Bot end-to-end test run. Usage: .venv/bin/python smoke_test.py"""
import time
from main import build_runtime

cfg, e2b, mem, agent = build_runtime()
results = []

def check(name, ok, detail=""):
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"\n      {detail}" if detail else ""))

print(f"Model: {cfg.active_model_label()}\n")

# 1. Real E2B sandbox
info = e2b.ensure_sandbox()
check("E2B sandbox up", info.get("ok") and info.get("driver") == "e2b_code_interpreter_sdk",
      f"{info.get('status')} {info.get('sandbox_id')}")

# 2. Runs in the cloud VM, not this Mac
r = e2b.run_bash("uname -s; whoami; hostname")
check("Code runs in E2B (Linux/user/e2b.local)", r.get("ok") and "Linux" in r["stdout"] and "user" in r["stdout"],
      r.get("stdout", r.get("error", "")).replace("\n", " | "))

# 3. Kernel state persists between calls
e2b.run_python("ark_secret_number = 41 + 1")
r = e2b.run_python("print(ark_secret_number)")
check("Python variables persist across calls", r.get("stdout") == "42", r.get("stdout") or r.get("stderr"))

# 4. Files persist
stamp = str(int(time.time()))
e2b.write_file("/home/user/ark_test.txt", f"hello from ark {stamp}")
r = e2b.read_file("/home/user/ark_test.txt")
check("Write + read file in /home/user", stamp in str(r.get("content", "")), str(r.get("content", r.get("error"))))

# 5. Preinstalled data stack
r = e2b.run_python("import pandas as pd, numpy as np\nprint(pd.DataFrame({'x': np.arange(5)})['x'].sum())")
check("pandas/numpy available", r.get("stdout") == "10", r.get("stdout") or r.get("stderr"))

# 6. Errors come back cleanly (no crash, no local fallback)
r = e2b.run_python("1/0")
check("Errors reported, not swallowed", (not r.get("ok")) and "ZeroDivisionError" in r.get("stderr", ""))
r = e2b.run_bash("exit 3")
check("Non-zero bash exit handled", r.get("exit_code") == 3, str(r.get("exit_code")))

# 7. Memory
saved = mem.save_fact("smoke_test", f"Smoke test ran at {stamp}", source="smoke_test")
check("Memory save", bool(saved.get("id")))

# 8. Full agent loop: Claude decides to use the sandbox
if cfg.active_provider() != "e2b_direct":
    resp = agent.chat("Using your sandbox, compute the 20th Fibonacci number (F1=F2=1). "
                      "Reply with just the number.", session_id="smoke_test")
    tools = [t.get("tool") or t.get("name") for t in resp.get("tool_calls", [])]
    check("Agent uses E2B tool and answers 6765", "6765" in str(resp.get("reply")) and any("e2b" in str(t) for t in tools),
          f"tools={tools} reply={str(resp.get('reply'))[:120]!r}")
else:
    check("Agent loop (no LLM key set)", False)

# 9b. Supabase memory + Storage round trip
print(f"      memory backend: {mem.backend}")
if mem.sb:
    hits = mem.list_facts(query=f"Smoke test ran at {stamp}")
    check("Fact stored in Supabase", any(stamp in h["fact"] for h in hits))
    a = agent.execute_tool("storage_save_file", {"sandbox_path": "/home/user/ark_test.txt",
                                                 "name": "smoke/ark_test.txt"})
    e2b.run_bash("rm -f /home/user/ark_test_restored.txt")
    b = agent.execute_tool("storage_load_file", {"name": "smoke/ark_test.txt",
                                                 "sandbox_path": "/home/user/ark_test_restored.txt"})
    r = e2b.read_file("/home/user/ark_test_restored.txt")
    check("Sandbox file → Storage → sandbox", a.get("ok") and b.get("ok") and stamp in str(r.get("content")),
          str(a.get("error") or b.get("error") or ""))
    snap = mem.sb.download("memory/MEMORY_SNAPSHOT.md").decode()
    check("Snapshot in Storage", stamp in snap)

# 9. AgentMail inbox
inbox = agent.email.list_messages(limit=5) if hasattr(agent, "email") else {"ok": False, "error": "agent.email missing"}
check("AgentMail inbox reachable", inbox.get("ok"), f"{inbox.get('count', '?')} messages" if inbox.get("ok") else inbox.get("error"))

print(f"\n{sum(results)}/{len(results)} passed")
