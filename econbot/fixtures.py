"""离线回放：把真实接口返回存成 fixture，本地没有外网也能验证整条流水线。"""

from __future__ import annotations

import json
from typing import Any, Dict, Optional

from .http import HttpError, Transport


class FixtureTransport(Transport):
    """按 URL 里的特征串匹配预存的响应。"""

    def __init__(self, path: str):
        with open(path, "r", encoding="utf-8") as fh:
            self.payloads: Dict[str, Any] = json.load(fh)

    def get_text(
        self,
        url: str,
        timeout: int = 12,
        headers: Optional[Dict[str, str]] = None,
        encoding: Optional[str] = None,
    ) -> str:
        for key, value in self.payloads.items():
            if key in url:
                return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        raise HttpError(f"fixture 中没有匹配到: {url}")
