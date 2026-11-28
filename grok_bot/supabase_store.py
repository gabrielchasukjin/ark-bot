"""
Minimal Supabase client (PostgREST + Storage) over httpx.
Uses the service-role / secret key server-side only; never expose it to a browser.
"""

from typing import Any, Dict, List, Optional
from urllib.parse import quote

import httpx


class SupabaseError(RuntimeError):
    pass


class SupabaseStore:
    def __init__(self, url: str, key: str, bucket: str = "ark-bot", timeout: float = 15.0) -> None:
        self.url = url.rstrip("/")
        self.bucket = bucket
        headers = {"apikey": key}
        if key.startswith("eyJ"):  # legacy JWT service_role key
            headers["Authorization"] = f"Bearer {key}"
        self.http = httpx.Client(headers=headers, timeout=timeout)

    # ---------- helpers ----------
    def _check(self, r: httpx.Response) -> httpx.Response:
        if r.status_code >= 400:
            raise SupabaseError(f"Supabase {r.status_code}: {r.text[:300]}")
        return r

    # ---------- database (PostgREST) ----------
    def select(self, table: str, params: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
        r = self.http.get(f"{self.url}/rest/v1/{table}", params=params or {"select": "*"})
        return self._check(r).json()

    def insert(self, table: str, rows: Any, upsert_on: Optional[str] = None) -> List[Dict[str, Any]]:
        prefer = ["return=representation"]
        params = {}
        if upsert_on:
            prefer.append("resolution=merge-duplicates")
            params["on_conflict"] = upsert_on
        r = self.http.post(f"{self.url}/rest/v1/{table}", json=rows, params=params,
                           headers={"Prefer": ",".join(prefer)})
        return self._check(r).json()

    def update(self, table: str, match: Dict[str, str], values: Dict[str, Any]) -> None:
        params = {k: f"eq.{v}" for k, v in match.items()}
        self._check(self.http.patch(f"{self.url}/rest/v1/{table}", params=params, json=values))

    # ---------- storage ----------
    def ensure_bucket(self) -> Dict[str, Any]:
        r = self.http.get(f"{self.url}/storage/v1/bucket/{self.bucket}")
        if r.status_code == 200:
            return {"ok": True, "bucket": self.bucket, "status": "exists"}
        r = self.http.post(f"{self.url}/storage/v1/bucket",
                           json={"id": self.bucket, "name": self.bucket, "public": False})
        self._check(r)
        return {"ok": True, "bucket": self.bucket, "status": "created"}

    def upload(self, path: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        r = self.http.post(f"{self.url}/storage/v1/object/{self.bucket}/{quote(path)}", content=data,
                           headers={"Content-Type": content_type, "x-upsert": "true"})
        self._check(r)
        return path

    def download(self, path: str) -> bytes:
        r = self.http.get(f"{self.url}/storage/v1/object/{self.bucket}/{quote(path)}")
        return self._check(r).content

    def list(self, prefix: str = "", limit: int = 100) -> List[Dict[str, Any]]:
        r = self.http.post(f"{self.url}/storage/v1/object/list/{self.bucket}",
                           json={"prefix": prefix, "limit": limit,
                                 "sortBy": {"column": "updated_at", "order": "desc"}})
        return self._check(r).json()
