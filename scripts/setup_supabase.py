#!/usr/bin/env python3
"""
One-time Supabase setup for Ark Bot.
  .venv/bin/python scripts/setup_supabase.py

1. Checks the tables from supabase/schema.sql exist.
2. Creates the private Storage bucket.
3. Copies local SQLite memory (data/grok_bot_memory.db) into Supabase — only if Supabase is empty,
   so it is safe to re-run. The local file is left untouched as a backup.
4. Uploads MEMORY_SNAPSHOT.md to Storage.
"""
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from grok_bot.config import BotConfig, scrub_secrets  # noqa: E402
from grok_bot.memory import MemoryDaemon  # noqa: E402
from grok_bot.supabase_store import SupabaseStore  # noqa: E402

cfg = BotConfig.from_env()
if not (cfg.supabase_url and cfg.supabase_key):
    sys.exit("Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY in .env first.")
sb = SupabaseStore(cfg.supabase_url, cfg.supabase_key, cfg.supabase_bucket)

print("1) Checking tables...")
for t in ("memories", "messages", "routines"):
    try:
        sb.select(t, {"select": "id", "limit": "1"})
        print(f"   ok  {t}")
    except Exception as e:
        sys.exit(f"   missing {t}: {scrub_secrets(str(e))}\n"
                 "   → Paste supabase/schema.sql into Supabase → SQL Editor → Run, then re-run this.")

print("2) Storage bucket...")
print("  ", sb.ensure_bucket())

print("3) Migrating local memory...")
db = cfg.db_path
if not db.exists():
    print("   no local database, skipping")
elif sb.select("memories", {"select": "id", "limit": "1"}) or sb.select("messages", {"select": "id", "limit": "1"}):
    print("   Supabase already has data, skipping (local file untouched)")
else:
    conn = sqlite3.connect(str(db)); conn.row_factory = sqlite3.Row
    mems = [{k: r[k] for k in ("topic", "fact", "source", "created_at")}
            for r in conn.execute("SELECT * FROM memories ORDER BY id")]
    msgs = [{k: r[k] for k in ("session_id", "role", "content", "response_id", "created_at")}
            for r in conn.execute("SELECT * FROM messages ORDER BY id")]
    routs = [{"name": r["name"], "prompt": r["prompt"], "interval_sec": r["interval_sec"],
              "last_run_at": r["last_run_at"], "last_result": r["last_result"],
              "enabled": bool(r["enabled"])} for r in conn.execute("SELECT * FROM routines ORDER BY id")]
    if mems: sb.insert("memories", mems)
    for i in range(0, len(msgs), 200): sb.insert("messages", msgs[i:i + 200])
    if routs: sb.insert("routines", routs, upsert_on="name")
    print(f"   copied {len(mems)} facts, {len(msgs)} messages, {len(routs)} routines")

print("4) Uploading memory snapshot...")
mem = MemoryDaemon(cfg)
mem._export_markdown_snapshot()
print(f"   backend={mem.backend}, files in bucket: {[i['name'] for i in sb.list('memory/')]}")
print("\nDone. Ark Bot now reads and writes memory in Supabase.")
