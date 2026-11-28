"""
Stateful E2B Cloud Sandbox Lifecycle Manager.

All code execution happens inside a real E2B Firecracker microVM via the official
`e2b_code_interpreter` SDK. There is deliberately NO local fallback: if the SDK is
missing, the API key is unset, or E2B is unreachable, every tool call fails with a
clear error instead of silently running code on the host machine.

- Persists sandbox_id to disk so /home/user files and kernel state survive restarts.
- Heartbeat TTL extension (`set_timeout`) keeps the microVM warm while the daemon runs.
"""

import json
import os
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from .config import BotConfig, scrub_secrets

DRIVER = "e2b_code_interpreter_sdk"


class E2BSandboxManager:
    def __init__(self, config: BotConfig) -> None:
        self.config = config
        self.sandbox: Any = None
        self.sandbox_id: Optional[str] = None
        self.driver: str = "uninitialized"
        self.created_at: Optional[str] = None
        self.last_heartbeat: Optional[str] = None
        self.execution_count: int = 0
        self._load_saved_state()

    # ---------- state ----------
    def _load_saved_state(self) -> None:
        if self.config.state_path.exists():
            try:
                data = json.loads(self.config.state_path.read_text(encoding="utf-8"))
                # Only trust IDs that came from the real SDK.
                if data.get("driver") == DRIVER:
                    self.sandbox_id = data.get("sandbox_id")
                    self.created_at = data.get("created_at")
            except Exception:
                pass

    def _save_state(self) -> None:
        try:
            payload = {
                "sandbox_id": self.sandbox_id,
                "driver": self.driver,
                "created_at": self.created_at,
                "last_heartbeat": self.last_heartbeat,
                "execution_count": self.execution_count,
            }
            self.config.state_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _err(self, msg: str) -> Dict[str, Any]:
        return {"ok": False, "driver": self.driver, "sandbox_id": self.sandbox_id,
                "error": scrub_secrets(msg)}

    # ---------- lifecycle ----------
    def ensure_sandbox(self) -> Dict[str, Any]:
        """Creates or reconnects to a real E2B microVM. Never falls back to local execution."""
        now_iso = datetime.now(timezone.utc).isoformat()
        if not self.config.e2b_api_key:
            self.driver = "unavailable"
            return self._err("E2B_API_KEY is not set in .env")
        try:
            from e2b_code_interpreter import Sandbox  # type: ignore
        except ImportError:
            self.driver = "unavailable"
            return self._err("e2b-code-interpreter is not installed. Run: "
                             ".venv/bin/pip install -r requirements.txt")

        os.environ["E2B_API_KEY"] = self.config.e2b_api_key

        if self.sandbox is not None:
            self.last_heartbeat = now_iso
            self._save_state()
            return {"ok": True, "driver": DRIVER, "sandbox_id": self.sandbox_id, "status": "active"}

        if self.sandbox_id:
            try:
                self.sandbox = Sandbox.connect(self.sandbox_id, api_key=self.config.e2b_api_key)
                self.sandbox.set_timeout(self.config.e2b_sandbox_timeout_sec)
                self.driver = DRIVER
                self.last_heartbeat = now_iso
                self._save_state()
                return {"ok": True, "driver": DRIVER, "sandbox_id": self.sandbox_id,
                        "status": "reconnected"}
            except Exception:
                self.sandbox = None
                self.sandbox_id = None  # expired or killed; create a new one

        try:
            self.sandbox = Sandbox.create(api_key=self.config.e2b_api_key,
                                          timeout=self.config.e2b_sandbox_timeout_sec)
        except Exception as e:
            self.sandbox = None
            self.driver = "unavailable"
            return self._err(f"Could not create E2B sandbox: {e}")

        self.sandbox_id = self.sandbox.sandbox_id
        self.driver = DRIVER
        self.created_at = now_iso
        self.last_heartbeat = now_iso
        self._save_state()
        return {"ok": True, "driver": DRIVER, "sandbox_id": self.sandbox_id, "status": "created"}

    def _require(self) -> Optional[Dict[str, Any]]:
        info = self.ensure_sandbox()
        return None if info.get("ok") and self.sandbox is not None else info

    def heartbeat(self) -> Dict[str, Any]:
        status = self.ensure_sandbox()
        if self.sandbox is not None:
            try:
                self.sandbox.set_timeout(self.config.e2b_sandbox_timeout_sec)
                self.last_heartbeat = datetime.now(timezone.utc).isoformat()
                self._save_state()
            except Exception as e:
                status["heartbeat_warning"] = scrub_secrets(str(e))
        return status

    # ---------- tools ----------
    def run_python(self, code: str, timeout: int = 60) -> Dict[str, Any]:
        bad = self._require()
        if bad:
            return bad
        self.execution_count += 1
        self._save_state()
        try:
            ex = self.sandbox.run_code(code, timeout=timeout)
            stdout = "".join(ex.logs.stdout or [])
            stderr = "".join(ex.logs.stderr or [])
            if ex.text and ex.text not in stdout:
                stdout = (stdout + ("\n" if stdout else "") + ex.text)
            err = None
            if ex.error:
                err = f"{ex.error.name}: {ex.error.value}\n{ex.error.traceback}"
            return {"ok": ex.error is None, "driver": DRIVER, "sandbox_id": self.sandbox_id,
                    "stdout": scrub_secrets(stdout.strip()),
                    "stderr": scrub_secrets((err or stderr).strip())}
        except Exception as e:
            return self._err(str(e))

    def run_bash(self, command: str, timeout: int = 60) -> Dict[str, Any]:
        bad = self._require()
        if bad:
            return bad
        self.execution_count += 1
        self._save_state()
        try:
            res = self.sandbox.commands.run(command, timeout=timeout)
        except Exception as e:
            # Non-zero exit raises CommandExitException, which still carries the output.
            if hasattr(e, "exit_code"):
                res = e
            else:
                return self._err(str(e))
        return {"ok": getattr(res, "exit_code", 1) == 0, "driver": DRIVER,
                "sandbox_id": self.sandbox_id, "exit_code": getattr(res, "exit_code", None),
                "stdout": scrub_secrets(getattr(res, "stdout", "") or ""),
                "stderr": scrub_secrets(getattr(res, "stderr", "") or "")}

    def write_file(self, path: str, content: str) -> Dict[str, Any]:
        bad = self._require()
        if bad:
            return bad
        try:
            self.sandbox.files.write(path, content)
            return {"ok": True, "driver": DRIVER, "sandbox_id": self.sandbox_id, "path": path}
        except Exception as e:
            return self._err(str(e))

    def read_file(self, path: str) -> Dict[str, Any]:
        bad = self._require()
        if bad:
            return bad
        try:
            data = self.sandbox.files.read(path)
            return {"ok": True, "driver": DRIVER, "sandbox_id": self.sandbox_id,
                    "path": path, "content": scrub_secrets(data)}
        except Exception as e:
            return self._err(str(e))

    def read_bytes(self, path: str) -> Dict[str, Any]:
        bad = self._require()
        if bad:
            return bad
        try:
            data = self.sandbox.files.read(path, format="bytes")
            return {"ok": True, "path": path, "data": bytes(data)}
        except Exception as e:
            return self._err(str(e))

    def write_bytes(self, path: str, data: bytes) -> Dict[str, Any]:
        bad = self._require()
        if bad:
            return bad
        try:
            self.sandbox.files.write(path, data)
            return {"ok": True, "driver": DRIVER, "sandbox_id": self.sandbox_id, "path": path,
                    "bytes": len(data)}
        except Exception as e:
            return self._err(str(e))

    def kill(self) -> Dict[str, Any]:
        """Terminates the E2B microVM to stop cloud billing."""
        sid = self.sandbox_id
        try:
            if self.sandbox is not None:
                self.sandbox.kill()
            elif sid and self.config.e2b_api_key:
                from e2b_code_interpreter import Sandbox  # type: ignore
                Sandbox.kill(sid, api_key=self.config.e2b_api_key)
        except Exception:
            pass
        self.sandbox = None
        self.sandbox_id = None
        self._save_state()
        return {"ok": True, "terminated_sandbox_id": sid}
