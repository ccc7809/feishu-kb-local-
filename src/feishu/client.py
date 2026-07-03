"""飞书 OpenAPI 通用客户端。

基于 `tenant_access_token` 调任意 open-apis 端点。
对 lark-oapi 没覆盖到的接口，这里直接走 requests。
"""
from __future__ import annotations

from typing import Any, Optional

import requests

from src.feishu.auth import FeishuAuth

API_BASE = "https://open.feishu.cn/open-apis"


class FeishuClient:
    """轻量 OpenAPI 客户端。

    用法：
        client = FeishuClient()
        data = client.get("/wiki/v2/spaces")
        data = client.post("/docx/v1/documents/.../raw_content", json={...})
    """

    def __init__(self, auth: Optional[FeishuAuth] = None, timeout: int = 30) -> None:
        self._auth = auth or FeishuAuth()
        self._timeout = timeout

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._auth.get_token()}",
            "Content-Type": "application/json; charset=utf-8",
        }

    def get(self, path: str, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        return self._request("GET", path, params=params)

    def post(self, path: str, json: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        return self._request("POST", path, json=json)

    def _request(
        self,
        method: str,
        path: str,
        params: Optional[dict[str, Any]] = None,
        json: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        url = path if path.startswith("http") else f"{API_BASE}{path}"
        resp = requests.request(
            method,
            url,
            headers=self._headers(),
            params=params,
            json=json,
            timeout=self._timeout,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"HTTP {resp.status_code} on {method} {url}: {resp.text[:300]}")
        data = resp.json()
        if data.get("code") not in (0, "0"):
            raise RuntimeError(
                f"飞书 API 错误: code={data.get('code')} msg={data.get('msg')}"
            )
        return data


__all__ = ["FeishuClient", "API_BASE"]