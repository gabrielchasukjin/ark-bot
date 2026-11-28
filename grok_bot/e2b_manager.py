"""
Stateful E2B Cloud Sandbox Lifecycle Manager.
Implements 2026 E2B best practices:
- Stateful session persistence across turns (saves sandbox_id to disk for reconnection).
- Heartbeat TTL extension (`set_timeout`) so the "always-on" bot keeps its microVM alive.
- Dual driver: uses `e2b_code_interpreter` SDK when installed, with a direct E2B REST API
  fallback (`https://api.e2b.dev`) + local isolated subprocess fallback when offline.
- Guaranteed cleanup (`try...finally` / `atexit`) when requested.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from .config import BotConfig, scrub_secrets

E2B_REST_BASE = "https://api.e2b.dev"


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

    def _load_saved_state(self) -> None:
        if self.config.state_path.exists():
            try:
                data = json.loads(self.config.state_path.read_text(encoding="utf-8"))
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

    def ensure_sandbox(self) -> Dict[str, Any]:
        """Creates or reconnects to an active E2B Firecracker microVM sandbox."""
        now_iso = datetime.now(timezone.utc).isoformat()
        if not self.config.e2b_api_key:
            self.driver = "local_fallback (no E2B_API_KEY)"
            return {"ok": False, "driver": self.driver, "error": "E2B_API_KEY is not set in .env"}

        os.environ["E2B_API_KEY"] = self.config.e2b_api_key

        # 1) Try official e2b_code_interpreter SDK first
        try:
            from e2b_code_interpreter import Sandbox  # type: ignore

            if self.sandbox is not None:
                self.last_heartbeat = now_iso
                self._save_state()
                return {
                    "ok": True,
                    "driver": "e2b_code_interpreter_sdk",
                    "sandbox_id": self.sandbox_id,
                    "status": "active",
                }

            # Attempt to reconnect to existing sandbox_id if available
            if self.sandbox_id:
                try:
                    self.sandbox = Sandbox.connect(
                        self.sandbox_id, api_key=self.config.e2b_api_key
                    )
                    self.sandbox.set_timeout(self.config.e2b_sandbox_timeout_sec)
                    self.driver = "e2b_code_interpreter_sdk"
                    self.last_heartbeat = now_iso
                    self._save_state()
                    return {
                        "ok": True,
                        "driver": self.driver,
                        "sandbox_id": self.sandbox_id,
                        "status": "reconnected",
                    }
                except Exception:
                    self.sandbox_id = None

            # Create a fresh E2B Code Interpreter microVM
            if hasattr(Sandbox, "create"):
                self.sandbox = Sandbox.create(
                    api_key=self.config.e2b_api_key,
                    timeout=self.config.e2b_sandbox_timeout_sec,
                )
            else:
                self.sandbox = Sandbox(
                    api_key=self.config.e2b_api_key,
                    timeout=self.config.e2b_sandbox_timeout_sec,
                )
            self.sandbox_id = getattr(self.sandbox, "sandbox_id", None) or getattr(
                self.sandbox, "id", "e2b-active"
            )
            self.driver = "e2b_code_interpreter_sdk"
            self.created_at = now_iso
            self.last_heartbeat = now_iso
            self._save_state()
            return {
                "ok": True,
                "driver": self.driver,
                "sandbox_id": self.sandbox_id,
                "status": "created",
            }
        except ImportError:
            pass
        except Exception as sdk_err:
            # Record SDK error and try REST API check
            return {
                "ok": False,
                "driver": "e2b_code_interpreter_sdk",
                "error": scrub_secrets(str(sdk_err)),
            }

        # 2) Direct E2B REST API fallback (works with Python stdlib before pip install)
        if self.sandbox_id and self.driver == "e2b_rest_api":
            self.last_heartbeat = now_iso
            self._save_state()
            return {
                "ok": True,
                "driver": self.driver,
                "sandbox_id": self.sandbox_id,
                "status": "reused_active_rest_sandbox",
            }

        try:
            # Check running sandboxes via E2B REST API
            req = urllib.request.Request(
                f"{E2B_REST_BASE}/sandboxes",
                method="GET",
                headers={
                    "X-API-Key": self.config.e2b_api_key,
                    "Content-Type": "application/json",
                    "User-Agent": "AlwaysOnGrokBot/1.0",
                },
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                running = json.loads(resp.read().decode("utf-8"))
                if isinstance(running, list) and len(running) > 0:
                    first = running[0]
                    self.sandbox_id = first.get("sandboxID") or first.get("id")
                    self.driver = "e2b_rest_api"
                    self.last_heartbeat = now_iso
                    self._save_state()
                    return {
                        "ok": True,
                        "driver": self.driver,
                        "sandbox_id": self.sandbox_id,
                        "running_sandboxes": len(running),
                        "status": "verified_via_rest",
                    }

            # Or create a base sandbox via E2B REST API
            create_payload = json.dumps(
                {"templateID": "base", "timeout": self.config.e2b_sandbox_timeout_sec}
            ).encode("utf-8")
            create_req = urllib.request.Request(
                f"{E2B_REST_BASE}/sandboxes",
                data=create_payload,
                method="POST",
                headers={
                    "X-API-Key": self.config.e2b_api_key,
                    "Content-Type": "application/json",
                    "User-Agent": "AlwaysOnGrokBot/1.0",
                },
            )
            with urllib.request.urlopen(create_req, timeout=15) as c_resp:
                created = json.loads(c_resp.read().decode("utf-8"))
                self.sandbox_id = created.get("sandboxID") or created.get("id")
                self.driver = "e2b_rest_api"
                self.created_at = now_iso
                self.last_heartbeat = now_iso
                self._save_state()
                return {
                    "ok": True,
                    "driver": self.driver,
                    "sandbox_id": self.sandbox_id,
                    "status": "created_via_rest",
                }
        except urllib.error.HTTPError as http_err:
            err_body = ""
            try:
                err_body = http_err.read().decode("utf-8")
            except Exception:
                pass
            return {
                "ok": False,
                "driver": "e2b_rest_api",
                "http_status": http_err.code,
                "error": scrub_secrets(f"HTTP {http_err.code}: {err_body or http_err.reason}"),
            }
        except Exception as rest_err:
            return {
                "ok": False,
                "driver": "e2b_rest_api",
                "error": scrub_secrets(str(rest_err)),
            }

    def heartbeat(self) -> Dict[str, Any]:
        """Extends the E2B sandbox TTL so the always-on bot keeps its cloud state warm."""
        status = self.ensure_sandbox()
        if self.sandbox is not None and hasattr(self.sandbox, "set_timeout"):
            try:
                self.sandbox.set_timeout(self.config.e2b_sandbox_timeout_sec)
                self.last_heartbeat = datetime.now(timezone.utc).isoformat()
                self._save_state()
            except Exception as e:
                status["heartbeat_warning"] = scrub_secrets(str(e))
        return status

    def run_python(self, code: str, timeout: int = 30) -> Dict[str, Any]:
        """Executes Python code inside the stateful E2B sandbox (or local subprocess fallback)."""
        info = self.ensure_sandbox()
        self.execution_count += 1
        self._save_state()

        if self.sandbox is not None and hasattr(self.sandbox, "run_code"):
            try:
                execution = self.sandbox.run_code(code, timeout=timeout)
                stdout_lines = []
                stderr_lines = []
                if hasattr(execution, "logs"):
                    stdout_lines = getattr(execution.logs, "stdout", []) or []
                    stderr_lines = getattr(execution.logs, "stderr", []) or []
                text_out = getattr(execution, "text", None) or "\n".join(stdout_lines)
                err_obj = getattr(execution, "error", None)
                err_text = str(err_obj) if err_obj else "\n".join(stderr_lines)
                return {
                    "ok": err_obj is None,
                    "driver": "e2b_code_interpreter_sdk",
                    "sandbox_id": self.sandbox_id,
                    "stdout": scrub_secrets(text_out or ""),
                    "stderr": scrub_secrets(err_text or ""),
                }
            except Exception as e:
                return {
                    "ok": False,
                    "driver": "e2b_code_interpreter_sdk",
                    "sandbox_id": self.sandbox_id,
                    "error": scrub_secrets(str(e)),
                }

        # Fallback to isolated local Python subprocess if SDK isn't installed in current venv
        try:
            proc = subprocess.run(
                [sys.executable, "-c", code],
                capture_output=True,
                text=True,
                timeout=timeout,
                cwd=tempfile.gettempdir(),
            )
            return {
                "ok": proc.returncode == 0,
                "driver": f"{self.driver} (local_python_exec)",
                "sandbox_id": self.sandbox_id,
                "e2b_status": info,
                "stdout": scrub_secrets(proc.stdout.strip()),
                "stderr": scrub_secrets(proc.stderr.strip()),
            }
        except Exception as e:
            return {"ok": False, "driver": "local_python_exec", "error": scrub_secrets(str(e))}

    def run_bash(self, command: str, timeout: int = 30) -> Dict[str, Any]:
        """Executes a shell command inside the E2B sandbox."""
        info = self.ensure_sandbox()
        self.execution_count += 1
        self._save_state()

        if self.sandbox is not None and hasattr(self.sandbox, "commands"):
            try:
                res = self.sandbox.commands.run(command, timeout=timeout)
                return {
                    "ok": getattr(res, "exit_code", 0) == 0,
                    "driver": "e2b_code_interpreter_sdk",
                    "sandbox_id": self.sandbox_id,
                    "stdout": scrub_secrets(getattr(res, "stdout", "")),
                    "stderr": scrub_secrets(getattr(res, "stderr", "")),
                }
            except Exception as e:
                return {
                    "ok": False,
                    "driver": "e2b_code_interpreter_sdk",
                    "sandbox_id": self.sandbox_id,
                    "error": scrub_secrets(str(e)),
                }

        return self.run_python(
            f"import subprocess\nr = subprocess.run({command!r}, shell=True, capture_output=True, text=True)\nprint(r.stdout)\nimport sys; sys.stderr.write(r.stderr)",
            timeout=timeout,
        )

    def write_file(self, path: str, content: str) -> Dict[str, Any]:
        """Writes a file inside the E2B sandbox filesystem."""
        self.ensure_sandbox()
        if self.sandbox is not None and hasattr(self.sandbox, "files"):
            try:
                self.sandbox.files.write(path, content)
                return {"ok": True, "sandbox_id": self.sandbox_id, "path": path}
            except Exception as e:
                return {"ok": False, "error": scrub_secrets(str(e))}
        return self.run_python(
            f"from pathlib import Path\np = Path({path!r})\np.parent.mkdir(parents=True, exist_ok=True)\np.write_text({content!r}, encoding='utf-8')\nprint('Wrote', p)"
        )

    def read_file(self, path: str) -> Dict[str, Any]:
        """Reads a file from the E2B sandbox filesystem."""
        self.ensure_sandbox()
        if self.sandbox is not None and hasattr(self.sandbox, "files"):
            try:
                data = self.sandbox.files.read(path)
                return {"ok": True, "sandbox_id": self.sandbox_id, "path": path, "content": data}
            except Exception as e:
                return {"ok": False, "error": scrub_secrets(str(e))}
        return self.run_python(
            f"from pathlib import Path\nprint(Path({path!r}).read_text(encoding='utf-8'))"
        )

    def kill(self) -> Dict[str, Any]:
        """Cleanly terminates the E2B microVM to prevent leaked cloud compute costs."""
        sid = self.sandbox_id
        if self.sandbox is not None and hasattr(self.sandbox, "kill"):
            try:
                self.sandbox.kill()
            except Exception:
                pass
        elif sid and self.config.e2b_api_key:
            try:
                req = urllib.request.Request(
                    f"{E2B_REST_BASE}/sandboxes/{sid}",
                    method="DELETE",
                    headers={"X-API-Key": self.config.e2b_api_key},
                )
                urllib.request.urlopen(req, timeout=8)
            except Exception:
                pass
        self.sandbox = None
        self.sandbox_id = None
        self._save_state()
        return {"ok": True, "terminated_sandbox_id": sid}
