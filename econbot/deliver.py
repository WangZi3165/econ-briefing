"""推送渠道：邮件（SMTP）、飞书、企业微信、钉钉。

所有渠道都通过环境变量配置；没配的渠道直接跳过，
任何一个渠道失败都不影响其它渠道。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import smtplib
import time
import urllib.parse
from email.header import Header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr
from typing import List, Optional, Tuple

from . import http


class DeliveryError(RuntimeError):
    pass


# --------------------------------------------------------------------------- #
# 环境变量
# --------------------------------------------------------------------------- #
def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def email_configured() -> bool:
    return bool(_env("SMTP_HOST") and _env("SMTP_USER") and _env("SMTP_PASS") and _env("MAIL_TO"))


def webhook_channels() -> List[str]:
    channels = []
    if _env("FEISHU_WEBHOOK"):
        channels.append("飞书")
    if _env("WECOM_WEBHOOK"):
        channels.append("企业微信")
    if _env("DINGTALK_WEBHOOK"):
        channels.append("钉钉")
    return channels


# --------------------------------------------------------------------------- #
# 邮件
# --------------------------------------------------------------------------- #
def send_email(subject: str, html_body: str, text_body: str = "") -> None:
    host = _env("SMTP_HOST")
    port = int(_env("SMTP_PORT", "465") or 465)
    user = _env("SMTP_USER")
    password = _env("SMTP_PASS")
    sender = _env("MAIL_FROM", user)
    recipients = [x.strip() for x in _env("MAIL_TO").replace(";", ",").split(",") if x.strip()]
    if not recipients:
        raise DeliveryError("MAIL_TO 为空")

    if text_body:
        msg = MIMEMultipart("alternative")
        msg.attach(MIMEText(text_body, "plain", "utf-8"))
        msg.attach(MIMEText(html_body, "html", "utf-8"))
    else:
        msg = MIMEText(html_body, "html", "utf-8")
    msg["Subject"] = Header(subject, "utf-8")
    msg["From"] = formataddr((str(Header("经济简报", "utf-8")), sender))
    msg["To"] = ", ".join(recipients)

    try:
        if port == 465:
            server = smtplib.SMTP_SSL(host, port, timeout=30)
        else:
            server = smtplib.SMTP(host, port, timeout=30)
            server.starttls()
        with server:
            server.login(user, password)
            server.sendmail(sender, recipients, msg.as_string())
    except smtplib.SMTPException as exc:
        raise DeliveryError(f"SMTP 发送失败：{exc}") from exc
    except OSError as exc:
        raise DeliveryError(f"无法连接邮件服务器：{exc}") from exc


# --------------------------------------------------------------------------- #
# 群机器人
# --------------------------------------------------------------------------- #
def send_feishu(text: str, title: str) -> None:
    url = _env("FEISHU_WEBHOOK")
    payload = {
        "msg_type": "interactive",
        "card": {
            "config": {"wide_screen_mode": True},
            "header": {
                "template": "blue",
                "title": {"tag": "plain_text", "content": title},
            },
            "elements": [{"tag": "div", "text": {"tag": "lark_md", "content": text}}],
        },
    }
    resp = http.post_json(url, payload)
    _check_webhook(resp, "飞书", ("code", "StatusCode"))


def send_wecom(text: str) -> None:
    url = _env("WECOM_WEBHOOK")
    payload = {"msgtype": "markdown", "markdown": {"content": _truncate_bytes(text, 3900)}}
    resp = http.post_json(url, payload)
    _check_webhook(resp, "企业微信", ("errcode",))


def send_dingtalk(text: str, title: str) -> None:
    url = _env("DINGTALK_WEBHOOK")
    secret = _env("DINGTALK_SECRET")
    if secret:
        stamp = str(round(time.time() * 1000))
        string_to_sign = f"{stamp}\n{secret}"
        digest = hmac.new(secret.encode(), string_to_sign.encode(), hashlib.sha256).digest()
        sign = urllib.parse.quote_plus(base64.b64encode(digest))
        joiner = "&" if "?" in url else "?"
        url = f"{url}{joiner}timestamp={stamp}&sign={sign}"
    payload = {"msgtype": "markdown", "markdown": {"title": title, "text": text}}
    resp = http.post_json(url, payload)
    _check_webhook(resp, "钉钉", ("errcode",))


def _check_webhook(resp: dict, name: str, keys: Tuple[str, ...]) -> None:
    if not isinstance(resp, dict):
        raise DeliveryError(f"{name} 返回异常：{resp!r}")
    for key in keys:
        if key in resp:
            code = resp[key]
            if code in (0, "0", 200, "200"):
                return
            raise DeliveryError(f"{name} 返回错误：{resp}")
    return


def _truncate_bytes(text: str, limit: int) -> str:
    """按 UTF-8 字节数截断，避免把中文截成半个字。"""
    raw = text.encode("utf-8")
    if len(raw) <= limit:
        return text
    cut = raw[: limit - 30].decode("utf-8", errors="ignore")
    return cut.rsplit("\n", 1)[0] + "\n\n…（内容较长，完整版请查看网页存档）"


# --------------------------------------------------------------------------- #
# 统一入口
# --------------------------------------------------------------------------- #
def deliver(subject: str, html_body: str, text_body: str, webhook_text: str,
            webhook_title: str) -> List[str]:
    """返回每个渠道的执行结果描述，便于在日志里一眼看清。"""
    results: List[str] = []

    if email_configured():
        try:
            send_email(subject, html_body, text_body)
            results.append("邮件 ✓")
        except Exception as exc:  # noqa: BLE001
            results.append(f"邮件 ✗ {exc}")
    else:
        results.append("邮件 - 未配置")

    for name in webhook_channels():
        try:
            if name == "飞书":
                send_feishu(webhook_text, webhook_title)
            elif name == "企业微信":
                send_wecom(webhook_text)
            elif name == "钉钉":
                send_dingtalk(webhook_text, webhook_title)
            results.append(f"{name} ✓")
        except Exception as exc:  # noqa: BLE001
            results.append(f"{name} ✗ {exc}")

    if not results:
        results.append("未配置任何推送渠道（只生成了本地文件）")
    return results


def summary_line(results: List[str]) -> str:
    return " | ".join(results)


def configured_channels() -> Optional[List[str]]:
    names = []
    if email_configured():
        names.append("邮件")
    names.extend(webhook_channels())
    return names or None
