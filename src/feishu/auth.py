"""飞书应用凭证与 token 管理。

只做一件事：维护一个可复用的 `tenant_access_token`。
- App 凭证从 config.feishu 拿。
- token 过期前自动刷新（飞书官方默认 2 小时）。
- 网络失败抛明确异常，让上层决定重试。
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from threading import Lock
from typing import Optional

import requests

from config import FeishuConfig, settings

TOKEN_URL = "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"


class FeishuAuthError(RuntimeError):
    """飞书凭证 / token 获取失败。"""


@dataclass
class _CachedToken:
    value: str
    expires_at: float  # unix timestamp


class FeishuAuth:
    """单例式 token 管理。

    用法：
        auth = FeishuAuth()
        token = auth.get_token()  # 自动按需刷新
    """

    def __init__(self, cfg: Optional[FeishuConfig] = None) -> None:
        self._cfg = cfg or settings.feishu
        self._cached: Optional[_CachedToken] = None
        self._lock = Lock()
        if not self._cfg.app_id or not self._cfg.app_secret:
            raise FeishuAuthError(
                "FEISHU_APP_ID / FEISHU_APP_SECRET 未配置。"
                "请复制 .env.example 为 .env 后填入。"
            )

    def get_token(self) -> str:
        """返回可用的 tenant_access_token；过期前自动续期。"""
        with self._lock:
            now = time.time()
            if self._cached and self._cached.expires_at - now > 60:
                return self._cached.value
            self._refresh()
            assert self._cached is not None
            return self._cached.value

    def _refresh(self) -> None:
        resp = requests.post(
            TOKEN_URL,
            json={"app_id": self._cfg.app_id, "app_secret": self._cfg.app_secret},
            timeout=10,
        )
        if resp.status_code != 200:
            raise FeishuAuthError(f"HTTP {resp.status_code}: {resp.text}")
        data = resp.json()
        if data.get("code") != 0:
            raise FeishuAuthError(f"飞书返回错误: code={data.get('code')} msg={data.get('msg')}")
        self._cached = _CachedToken(
            value=data["tenant_access_token"],
            expires_at=time.time() + int(data.get("expire", 7200)),
        )


__all__ = ["FeishuAuth", "FeishuAuthError"]