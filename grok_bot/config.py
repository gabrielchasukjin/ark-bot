"""
Configuration loader for Ark Bot (Claude / Grok + E2B + AgentMail).
Reads .env without external dependencies and scrubs all API keys from logs/memory.
"""

import os
import re
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
ENV_PATH = BASE_DIR / ".env"
DATA_DIR = BASE_DIR / "data"


def load_env_file(path: Path = ENV_PATH) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        key = k.strip()
        val = v.strip().strip('"').strip("'")
        if key:
            os.environ[key] = val


SECRET_PATTERNS = [
    re.compile(r"e2b_[a-zA-Z0-9]{20,}"),
    re.compile(r"am_[a-zA-Z0-9_\-]{20,}"),
    re.compile(r"xai-[a-zA-Z0-9_\-]{20,}"),
    re.compile(r"sk-ant-[a-zA-Z0-9_\-]{20,}"),
    re.compile(r"sk-[a-zA-Z0-9_\-]{20,}"),
    re.compile(r"sb_secret_[a-zA-Z0-9_\-]{20,}"),
    re.compile(r"eyJ[a-zA-Z0-9_\-]{10,}\.[a-zA-Z0-9_\-]{10,}\.[a-zA-Z0-9_\-]{10,}"),
]


def scrub_secrets(text: str) -> str:
    """Scrubs API keys from logs and memory before persisting."""
    if not text:
        return text
    cleaned = text
    for pat in SECRET_PATTERNS:
        cleaned = pat.sub("[REDACTED_SECRET]", cleaned)
    return cleaned


@dataclass
class BotConfig:
    e2b_api_key: str
    agentmail_api_key: str
    agentmail_inbox_id: str
    anthropic_api_key: str
    anthropic_model: str
    xai_api_key: str
    xai_base_url: str
    xai_model: str
    xai_reasoning_effort: str
    e2b_sandbox_timeout_sec: int
    e2b_heartbeat_interval_sec: int
    host: str
    port: int
    db_path: Path
    state_path: Path
    supabase_url: str = ""
    supabase_key: str = ""
    supabase_bucket: str = "ark-bot"

    @classmethod
    def from_env(cls) -> "BotConfig":
        load_env_file()
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        ant_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
        xai_key = os.environ.get("XAI_API_KEY", "").strip()
        if xai_key.startswith("sk-ant-") and not ant_key:
            ant_key = xai_key
            xai_key = ""
        return cls(
            e2b_api_key=os.environ.get("E2B_API_KEY", "").strip(),
            agentmail_api_key=os.environ.get("AGENTMAIL_API_KEY", "").strip(),
            agentmail_inbox_id=os.environ.get(
                "AGENTMAIL_INBOX_ID", "gabriel-ark-bot@agentmail.to"
            ).strip(),
            anthropic_api_key=ant_key,
            anthropic_model=os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-5").strip(),
            xai_api_key=xai_key,
            xai_base_url=os.environ.get("XAI_BASE_URL", "https://api.x.ai/v1").strip(),
            xai_model=os.environ.get("XAI_MODEL", "grok-4.7").strip(),
            xai_reasoning_effort=os.environ.get("XAI_REASONING_EFFORT", "medium").strip(),
            e2b_sandbox_timeout_sec=int(os.environ.get("E2B_SANDBOX_TIMEOUT_SEC", "3600")),
            e2b_heartbeat_interval_sec=int(os.environ.get("E2B_HEARTBEAT_INTERVAL_SEC", "120")),
            host=os.environ.get("BOT_HOST", "127.0.0.1").strip(),
            port=int(os.environ.get("BOT_PORT", "8080")),
            db_path=DATA_DIR / "grok_bot_memory.db",
            state_path=DATA_DIR / "sandbox_state.json",
            supabase_url=os.environ.get("SUPABASE_URL", "").strip(),
            supabase_key=(os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
                          or os.environ.get("SUPABASE_SECRET_KEY", "")).strip(),
            supabase_bucket=os.environ.get("SUPABASE_BUCKET", "ark-bot").strip() or "ark-bot",
        )

    def active_provider(self) -> str:
        if self.xai_api_key:
            return "xai"
        if self.anthropic_api_key:
            return "anthropic"
        return "e2b_direct"

    def active_model_label(self) -> str:
        if self.xai_api_key:
            return f"xAI {self.xai_model}"
        if self.anthropic_api_key:
            return f"Anthropic {self.anthropic_model}"
        return "E2B Direct Mode (No LLM key set)"

    def masked_e2b_key(self) -> str:
        if not self.e2b_api_key:
            return "(not set)"
        if len(self.e2b_api_key) <= 10:
            return "***"
        return f"{self.e2b_api_key[:8]}...{self.e2b_api_key[-4:]}"

    def masked_agentmail_key(self) -> str:
        if not self.agentmail_api_key:
            return "(not set)"
        if len(self.agentmail_api_key) <= 10:
            return "***"
        return f"{self.agentmail_api_key[:8]}...{self.agentmail_api_key[-4:]}"

    def masked_llm_key(self) -> str:
        key = self.xai_api_key or self.anthropic_api_key
        if not key:
            return "(not set)"
        if len(key) <= 12:
            return "***"
        return f"{key[:10]}...{key[-4:]}"

    def masked_xai_key(self) -> str:
        return self.masked_llm_key()
