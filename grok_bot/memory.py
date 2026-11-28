"""
Persistent Memory & Scheduled Routines.

Backends:
- Supabase (when SUPABASE_URL + SUPABASE_SERVICE_ROLE_KEY are set): memories, messages and
  routines live in Postgres; MEMORY_SNAPSHOT.md is uploaded to the private Storage bucket.
- Local SQLite fallback (data/grok_bot_memory.db + data/MEMORY_SNAPSHOT.md) otherwise.

All text is secret-scrubbed before it is written anywhere.
"""

import re
import sqlite3
import sys
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .config import BotConfig, scrub_secrets
from .supabase_store import SupabaseStore

SNAPSHOT_PATH = "memory/MEMORY_SNAPSHOT.md"
DEFAULT_ROUTINE = ("sandbox_health_probe",
                   "Verify E2B cloud sandbox health, Python environment, and disk space.", 1800)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class MemoryDaemon:
    def __init__(self, config: BotConfig) -> None:
        self.config = config
        self.db_path = config.db_path
        self.markdown_path = config.db_path.parent / "MEMORY_SNAPSHOT.md"
        self.sb: Optional[SupabaseStore] = None
        if config.supabase_url and config.supabase_key:
            self.sb = SupabaseStore(config.supabase_url, config.supabase_key, config.supabase_bucket)
            self.backend = "supabase"
            self._init_supabase()
        else:
            self.backend = "sqlite"
            self._init_db()

    # ================= init =================
    def _init_supabase(self) -> None:
        try:
            if not self.sb.select("routines", {"select": "id", "limit": "1"}):
                name, prompt, interval = DEFAULT_ROUTINE
                self.sb.insert("routines", {"name": name, "prompt": prompt,
                                            "interval_sec": interval}, upsert_on="name")
        except Exception as e:
            print(f"[memory] Supabase init warning: {scrub_secrets(str(e))}", file=sys.stderr)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, topic TEXT NOT NULL, fact TEXT NOT NULL,
                    source TEXT DEFAULT 'agent', created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, role TEXT NOT NULL,
                    content TEXT NOT NULL, response_id TEXT, created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS routines (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, prompt TEXT NOT NULL,
                    interval_sec INTEGER NOT NULL DEFAULT 3600, last_run_at TEXT, last_result TEXT,
                    enabled INTEGER NOT NULL DEFAULT 1);
                """
            )
            if conn.execute("SELECT COUNT(*) AS c FROM routines").fetchone()["c"] == 0:
                conn.execute("INSERT INTO routines (name, prompt, interval_sec, enabled) VALUES (?, ?, ?, 1)",
                             DEFAULT_ROUTINE)

    # ================= facts =================
    def save_fact(self, topic: str, fact: str, source: str = "agent") -> Dict[str, Any]:
        clean_topic = scrub_secrets(topic.strip()) or "general"
        clean_fact = scrub_secrets(fact.strip())
        now_iso = _now()
        if self.sb:
            try:
                row = self.sb.insert("memories", {"topic": clean_topic, "fact": clean_fact,
                                                  "source": source, "created_at": now_iso})[0]
                fact_id = row["id"]
            except Exception as e:
                return {"ok": False, "error": scrub_secrets(str(e))}
        else:
            with self._connect() as conn:
                fact_id = conn.execute(
                    "INSERT INTO memories (topic, fact, source, created_at) VALUES (?, ?, ?, ?)",
                    (clean_topic, clean_fact, source, now_iso)).lastrowid
        self._export_markdown_snapshot()
        return {"id": fact_id, "topic": clean_topic, "fact": clean_fact, "created_at": now_iso,
                "backend": self.backend}

    def list_facts(self, query: Optional[str] = None, limit: int = 25) -> List[Dict[str, Any]]:
        if self.sb:
            params = {"select": "*", "order": "id.desc", "limit": str(limit)}
            if query and query.strip():
                q = re.sub(r"[,()*%\\]", " ", query.strip())
                params["or"] = f"(topic.ilike.*{q}*,fact.ilike.*{q}*)"
            try:
                return self.sb.select("memories", params)
            except Exception as e:
                print(f"[memory] list_facts failed: {scrub_secrets(str(e))}", file=sys.stderr)
                return []
        with self._connect() as conn:
            if query:
                like_q = f"%{query.strip()}%"
                rows = conn.execute(
                    "SELECT * FROM memories WHERE topic LIKE ? OR fact LIKE ? ORDER BY id DESC LIMIT ?",
                    (like_q, like_q, limit)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM memories ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    # ================= messages =================
    def log_message(self, session_id: str, role: str, content: str,
                    response_id: Optional[str] = None) -> None:
        row = {"session_id": session_id, "role": role, "content": scrub_secrets(content),
               "response_id": response_id, "created_at": _now()}
        if self.sb:
            try:
                self.sb.insert("messages", row)
            except Exception as e:
                print(f"[memory] log_message failed: {scrub_secrets(str(e))}", file=sys.stderr)
            return
        with self._connect() as conn:
            conn.execute("INSERT INTO messages (session_id, role, content, response_id, created_at) "
                         "VALUES (:session_id, :role, :content, :response_id, :created_at)", row)

    def get_recent_messages(self, session_id: str = "default", limit: int = 20) -> List[Dict[str, Any]]:
        if self.sb:
            try:
                rows = self.sb.select("messages", {"select": "*", "session_id": f"eq.{session_id}",
                                                   "order": "id.desc", "limit": str(limit)})
            except Exception as e:
                print(f"[memory] get_recent_messages failed: {scrub_secrets(str(e))}", file=sys.stderr)
                rows = []
            return list(reversed(rows))
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM messages WHERE session_id = ? ORDER BY id DESC LIMIT ?",
                                (session_id, limit)).fetchall()
        return [dict(r) for r in reversed(rows)]

    # ================= routines =================
    def list_routines(self) -> List[Dict[str, Any]]:
        if self.sb:
            try:
                return self.sb.select("routines", {"select": "*", "order": "id.asc"})
            except Exception:
                return []
        with self._connect() as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM routines ORDER BY id ASC").fetchall()]

    def add_routine(self, name: str, prompt: str, interval_sec: Optional[int] = None) -> Dict[str, Any]:
        if self.sb:
            self.sb.insert("routines", {"name": name.strip(), "prompt": scrub_secrets(prompt.strip()),
                                        "interval_sec": int(interval_sec) if interval_sec is not None else None,
                                        "enabled": True},
                           upsert_on="name")
        else:
            with self._connect() as conn:
                conn.execute(
                    "INSERT INTO routines (name, prompt, interval_sec, enabled) VALUES (?, ?, ?, 1) "
                    "ON CONFLICT(name) DO UPDATE SET prompt=excluded.prompt, "
                    "interval_sec=excluded.interval_sec, enabled=1",
                    (name.strip(), scrub_secrets(prompt.strip()), int(interval_sec or 3600)))  # local table requires a value
        return {"ok": True, "name": name, "interval_sec": interval_sec}

    def update_routine_run(self, name: str, result: str) -> None:
        vals = {"last_run_at": _now(), "last_result": scrub_secrets(result)[:2000]}
        if self.sb:
            try:
                self.sb.update("routines", {"name": name}, vals)
            except Exception:
                pass
            return
        with self._connect() as conn:
            conn.execute("UPDATE routines SET last_run_at = ?, last_result = ? WHERE name = ?",
                         (vals["last_run_at"], vals["last_result"], name))

    # ================= snapshot =================
    def build_memory_context_block(self, limit: int = 12) -> str:
        facts = self.list_facts(limit=limit)
        if not facts:
            return "No saved long-term memories yet."
        return "\n".join(f"- [{f['topic']}] {f['fact']}" for f in facts)

    def render_snapshot(self) -> str:
        lines = ["# Ark Bot Long-Term Memory Snapshot", "",
                 f"*Last updated: {_now()} · backend: {self.backend}*", ""]
        for f in self.list_facts(limit=100):
            lines.append(f"- **`{f['topic']}`** ({f['created_at']}): {f['fact']}")
        return "\n".join(lines) + "\n"

    def _export_markdown_snapshot(self) -> None:
        text = self.render_snapshot()
        if self.sb:
            try:
                self.sb.upload(SNAPSHOT_PATH, text.encode("utf-8"), "text/markdown; charset=utf-8")
            except Exception as e:
                print(f"[memory] snapshot upload failed: {scrub_secrets(str(e))}", file=sys.stderr)
        else:
            self.markdown_path.write_text(text, encoding="utf-8")
