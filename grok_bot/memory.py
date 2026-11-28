"""
Persistent Memory & Scheduled Routines Daemon.
Implements xAI Grok Build / Memory Daemon best practices:
- SQLite durable storage for chat turns, macro-level memory facts, and scheduled background routines.
- Automatic secret scrubbing before writing to disk so API keys are never leaked into memory context.
- Markdown topic snapshot export (`data/MEMORY_SNAPSHOT.md`) for transparent human inspection.
"""

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import BotConfig, scrub_secrets


class MemoryDaemon:
    def __init__(self, config: BotConfig) -> None:
        self.config = config
        self.db_path = config.db_path
        self.markdown_path = config.db_path.parent / "MEMORY_SNAPSHOT.md"
        self._init_db()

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
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    topic TEXT NOT NULL,
                    fact TEXT NOT NULL,
                    source TEXT DEFAULT 'agent',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    response_id TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS routines (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    prompt TEXT NOT NULL,
                    interval_sec INTEGER NOT NULL DEFAULT 3600,
                    last_run_at TEXT,
                    last_result TEXT,
                    enabled INTEGER NOT NULL DEFAULT 1
                );
                """
            )
            # Seed a default proactive routine if none exist
            cur = conn.execute("SELECT COUNT(*) as cnt FROM routines")
            if cur.fetchone()["cnt"] == 0:
                conn.execute(
                    """
                    INSERT INTO routines (name, prompt, interval_sec, enabled)
                    VALUES (?, ?, ?, 1)
                    """,
                    (
                        "sandbox_health_probe",
                        "Verify E2B cloud sandbox health, Python environment, and disk space.",
                        1800,
                    ),
                )

    def save_fact(self, topic: str, fact: str, source: str = "agent") -> Dict[str, Any]:
        clean_topic = scrub_secrets(topic.strip()) or "general"
        clean_fact = scrub_secrets(fact.strip())
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO memories (topic, fact, source, created_at) VALUES (?, ?, ?, ?)",
                (clean_topic, clean_fact, source, now_iso),
            )
            fact_id = cur.lastrowid
        self._export_markdown_snapshot()
        return {"id": fact_id, "topic": clean_topic, "fact": clean_fact, "created_at": now_iso}

    def list_facts(self, query: Optional[str] = None, limit: int = 25) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            if query:
                like_q = f"%{query.strip()}%"
                rows = conn.execute(
                    "SELECT * FROM memories WHERE topic LIKE ? OR fact LIKE ? ORDER BY id DESC LIMIT ?",
                    (like_q, like_q, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM memories ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
        return [dict(r) for r in rows]

    def log_message(
        self, session_id: str, role: str, content: str, response_id: Optional[str] = None
    ) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO messages (session_id, role, content, response_id, created_at) VALUES (?, ?, ?, ?, ?)",
                (session_id, role, scrub_secrets(content), response_id, now_iso),
            )

    def get_recent_messages(self, session_id: str = "default", limit: int = 20) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM messages WHERE session_id = ? ORDER BY id DESC LIMIT ?",
                (session_id, limit),
            ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def list_routines(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM routines ORDER BY id ASC").fetchall()
        return [dict(r) for r in rows]

    def add_routine(self, name: str, prompt: str, interval_sec: int = 3600) -> Dict[str, Any]:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO routines (name, prompt, interval_sec, enabled)
                VALUES (?, ?, ?, 1)
                ON CONFLICT(name) DO UPDATE SET prompt=excluded.prompt, interval_sec=excluded.interval_sec, enabled=1
                """,
                (name.strip(), scrub_secrets(prompt.strip()), int(interval_sec)),
            )
        return {"ok": True, "name": name, "interval_sec": interval_sec}

    def update_routine_run(self, name: str, result: str) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                "UPDATE routines SET last_run_at = ?, last_result = ? WHERE name = ?",
                (now_iso, scrub_secrets(result)[:2000], name),
            )

    def build_memory_context_block(self, limit: int = 12) -> str:
        facts = self.list_facts(limit=limit)
        if not facts:
            return "No saved long-term memories yet."
        lines = [f"- [{f['topic']}] {f['fact']}" for f in facts]
        return "\n".join(lines)

    def _export_markdown_snapshot(self) -> None:
        facts = self.list_facts(limit=100)
        lines = [
            "# Grok Bot Long-Term Memory Snapshot",
            "",
            f"*Last updated: {datetime.now(timezone.utc).isoformat()}*",
            "",
        ]
        for f in facts:
            lines.append(f"- **`{f['topic']}`** ({f['created_at']}): {f['fact']}")
        self.markdown_path.write_text("\n".join(lines), encoding="utf-8")
