"""极简 HTTP 封装：只用标准库，失败自动重试。

测试或离线演示时可以用 set_transport() 换掉底层实现，
这样采集解析逻辑可以在没有外网的环境里被完整验证。
"""

from __future__ import annotations

import gzip
import io
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

_warnings: List[str] = []


def log_warning(message: str, brief: Optional[str] = None) -> None:
    """记录采集过程中的局部失败。

    message 打到日志里方便排查；brief 会出现在简报的「数据说明」里，
    应当是一句人话，不要把堆栈或长 URL 塞给读者。
    """
    _warnings.append(brief or message)
    print(f"[warn] {message}", file=sys.stderr)


def drain_warnings() -> List[str]:
    out = list(_warnings)
    _warnings.clear()
    return out


def log_detail(message: str) -> None:
    """只写日志、不进简报，用于逐个标的的失败细节。"""
    print(f"[warn] {message}", file=sys.stderr)


class HttpError(RuntimeError):
    pass


class Transport:
    def get_text(
        self,
        url: str,
        timeout: int = 12,
        headers: Optional[Dict[str, str]] = None,
        encoding: Optional[str] = None,
    ) -> str:
        raise NotImplementedError


class UrllibTransport(Transport):
    def get_text(
        self,
        url: str,
        timeout: int = 12,
        headers: Optional[Dict[str, str]] = None,
        encoding: Optional[str] = None,
    ) -> str:
        merged = {
            "User-Agent": USER_AGENT,
            "Accept": "*/*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Referer": "https://quote.eastmoney.com/",
        }
        merged.update(headers or {})
        req = urllib.request.Request(url, headers=merged)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                raw = gzip.GzipFile(fileobj=io.BytesIO(raw)).read()
            charset = encoding or resp.headers.get_content_charset() or "utf-8"
            try:
                return raw.decode(charset)
            except (LookupError, UnicodeDecodeError):
                return raw.decode("utf-8", errors="replace")


_transport: Transport = UrllibTransport()


def set_transport(t: Transport) -> None:
    global _transport
    _transport = t


def get_transport() -> Transport:
    return _transport


def get_text(
    url: str,
    timeout: int = 12,
    retries: int = 0,
    headers: Optional[Dict[str, str]] = None,
    encoding: Optional[str] = None,
) -> str:
    last: Optional[Exception] = None
    for attempt in range(retries + 1):
        try:
            return _transport.get_text(url, timeout=timeout, headers=headers, encoding=encoding)
        except Exception as exc:  # noqa: BLE001 - 采集端要尽量不中断
            last = exc
            if attempt < retries:
                time.sleep(1.0)
    raise HttpError(f"请求失败: {urllib.parse.urlsplit(url).netloc} ({last})")


def get_json(
    url: str,
    timeout: int = 12,
    retries: int = 0,
    headers: Optional[Dict[str, str]] = None,
    encoding: Optional[str] = None,
) -> Any:
    text = get_text(url, timeout=timeout, retries=retries, headers=headers, encoding=encoding)
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise HttpError(f"返回不是合法 JSON: {url}") from exc


def post_json(
    url: str,
    payload: Any,
    headers: Optional[dict] = None,
    timeout: int = 60,
) -> Any:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    merged = {
        "User-Agent": USER_AGENT,
        "Content-Type": "application/json; charset=utf-8",
        "Accept": "application/json",
    }
    merged.update(headers or {})
    req = urllib.request.Request(url, data=body, headers=merged, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                raw = gzip.GzipFile(fileobj=io.BytesIO(raw)).read()
            return json.loads(raw.decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise HttpError(f"HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise HttpError(f"网络错误: {exc.reason}") from exc
