#!/usr/bin/env python3
"""每日经济形势简报机器人 —— 入口。

常用用法：
    python main.py                     # 采集 + 生成 + 按环境变量推送
    python main.py --dry-run           # 只生成，不推送
    python main.py --demo              # 用本地样例数据跑通全流程（不联网）
    python main.py --selftest          # 逐个数据源自检，不生成简报
    python main.py --publish --dry-run # 额外生成 docs/ 网页存档
"""

from __future__ import annotations

import argparse
import glob
import os
import sys
import time
import traceback
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from econbot import collect, config, deliver, http, render, store, summarize
from econbot.fixtures import FixtureTransport
from econbot.model import Snapshot

ROOT = os.path.dirname(os.path.abspath(__file__))
OUTPUT_DIR = os.path.join(ROOT, "output")
DOCS_DIR = os.path.join(ROOT, "docs")
DATA_DIR = os.path.join(ROOT, "data")
CACHE_PATH = os.path.join(DATA_DIR, "last_snapshot.json")
FIXTURE_PATH = os.path.join(ROOT, "fixtures", "demo_payloads.json")
KEEP_DAYS = 90


def main(argv: Optional[List[str]] = None) -> int:
    _force_utf8()
    args = _parse_args(argv)
    config_path = args.config
    if config_path == "config.json" and not os.path.isabs(config_path):
        config_path = os.path.join(ROOT, "config.json")
    cfg = config.load(config_path)

    if args.selftest:
        return _selftest(cfg)

    if args.demo:
        if not os.path.exists(FIXTURE_PATH):
            print(f"缺少演示数据：{FIXTURE_PATH}", file=sys.stderr)
            return 2
        http.set_transport(FixtureTransport(FIXTURE_PATH))

    title = cfg.get("title", "每日经济形势简报")
    since = time.time()

    previous = None if args.demo else store.load(os.path.join(ROOT, CACHE_PATH))
    snap = collect.collect_all(cfg, previous)
    snap.demo = bool(args.demo)
    snap.warnings.extend(http.drain_warnings())

    if not snap.quotes and not snap.china and not snap.news:
        print("所有数据源都失败了，本次不生成简报。", file=sys.stderr)
        return 1

    briefing = summarize.summarize(snap, cfg)

    date_str = snap.generated_at.strftime("%Y-%m-%d")
    markdown = render.render_markdown(snap, briefing, title)
    html_doc = render.render_html(snap, briefing, title, archive=_recent_archive())
    email_html = render.render_email_html(snap, briefing, title, url=_pages_url(date_str))
    webhook_text = render.render_webhook(snap, briefing, title, url=_pages_url(date_str))
    subject = f"{title} · {date_str}｜{briefing.headline}"

    os.makedirs(os.path.join(ROOT, OUTPUT_DIR), exist_ok=True)
    md_path = os.path.join(ROOT, OUTPUT_DIR, f"{date_str}.md")
    html_path = os.path.join(ROOT, OUTPUT_DIR, f"{date_str}.html")
    _write(md_path, markdown)
    _write(html_path, html_doc)
    print(f"已生成：{_rel(md_path)}、{_rel(html_path)}")

    if args.publish:
        _publish(date_str, html_doc, title, snap)

    if not args.demo and not args.dry_run:
        store.save(snap, os.path.join(ROOT, CACHE_PATH))

    dry_run = args.dry_run or (args.demo and not args.send)
    if dry_run:
        print("\n--- 简报预览 ---")
        print(markdown)
        print("--- 预览结束 ---")
    else:
        results = deliver.deliver(subject, email_html, markdown, webhook_text, subject)
        for line in results:
            print(f"推送：{line}")

    print(f"耗时 {time.time() - since:.1f}s，数据源告警 {len(snap.warnings)} 条")
    for warning in snap.warnings:
        print(f"  ! {warning}")
    return 0


# --------------------------------------------------------------------------- #
# 往期存档
# --------------------------------------------------------------------------- #
def _recent_archive(limit: int = 14) -> List[Tuple[str, str]]:
    if not os.path.isdir(os.path.join(ROOT, DOCS_DIR)):
        return []
    out: List[Tuple[str, str]] = []
    for path in sorted(glob.glob(os.path.join(ROOT, DOCS_DIR, "2*.html")), reverse=True):
        stem = os.path.splitext(os.path.basename(path))[0]
        out.append((f"{stem}.html", _date_label(stem)))
    return out[:limit]


def _all_archive() -> List[Tuple[str, str]]:
    if not os.path.isdir(os.path.join(ROOT, DOCS_DIR)):
        return []
    out: List[Tuple[str, str]] = []
    for path in sorted(glob.glob(os.path.join(ROOT, DOCS_DIR, "2*.html")), reverse=True):
        stem = os.path.splitext(os.path.basename(path))[0]
        out.append((f"{stem}.html", _date_label(stem)))
    return out


def _date_label(stem: str) -> str:
    try:
        dt = datetime.strptime(stem, "%Y-%m-%d")
        return f"{dt.year}年{dt.month}月{dt.day}日"
    except ValueError:
        return stem


def _publish(date_str: str, html_doc: str, title: str, snap: Snapshot) -> None:
    docs = os.path.join(ROOT, DOCS_DIR)
    os.makedirs(docs, exist_ok=True)
    _write(os.path.join(docs, f"{date_str}.html"), html_doc)
    # 最新一期同时写成 index.html，手机收藏一个地址就够了
    _write(os.path.join(docs, "index.html"), html_doc)
    _write(os.path.join(docs, "archive.html"), render.render_index(_all_archive(), title))
    _prune(docs)
    print(f"已写入网页存档：{_rel(os.path.join(docs, 'index.html'))}")


def _prune(docs: str) -> None:
    files = sorted(glob.glob(os.path.join(docs, "2*.html")), reverse=True)
    for path in files[KEEP_DAYS:]:
        try:
            os.remove(path)
        except OSError:
            pass


# --------------------------------------------------------------------------- #
# 自检
# --------------------------------------------------------------------------- #
def _selftest(cfg: Dict[str, Any]) -> int:
    print(f"Python {sys.version.split()[0]}，开始数据源自检……\n")
    checks = [
        ("行情（东方财富）", lambda: _report_quotes(cfg)),
        ("国内宏观（东方财富）", lambda: _count_line(collect.fetch_china_macro(cfg), len(cfg["china_macro"]))),
        ("海外宏观（FRED）", lambda: _count_line(collect.fetch_us_macro(cfg), len(cfg["us_macro"]))),
        ("新闻（东方财富 / 新浪 / Google）", lambda: _count_line(collect.fetch_news(cfg), None, "条")),
    ]
    failed = 0
    for name, fn in checks:
        start = time.time()
        try:
            detail = fn()
            print(f"  ✓ {name:<22} {detail}  ({time.time() - start:.1f}s)")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"  ✗ {name:<22} {exc}  ({time.time() - start:.1f}s)")
    print()
    print("推送渠道：" + (", ".join(deliver.configured_channels() or ["未配置（只生成文件）"])))
    for warning in http.drain_warnings():
        print(f"  ! {warning}")
    if failed == len(checks):
        print("\n所有数据源都不可用，请检查网络或数据源是否变更。")
        return 1
    if failed:
        print(f"\n有 {failed} 类数据源不可用；能用的部分仍会正常出简报。")
        return 0
    print("\n全部数据源正常。")
    return 0


def _report_quotes(cfg: Dict[str, Any]) -> str:
    quotes = collect.fetch_quotes(cfg)
    if not quotes:
        raise RuntimeError("未取到任何行情")
    sample = quotes[0]
    return f"{len(quotes)} 个标的，示例 {sample.label} {sample.fmt_value()} {sample.fmt_change()}"


def _count_line(items: List[Any], expected: Optional[int] = None, unit: str = "项") -> str:
    if not items:
        raise RuntimeError("一条数据也没取到")
    if expected:
        return f"{len(items)}/{expected} {unit}"
    return f"{len(items)} {unit}"


# --------------------------------------------------------------------------- #
# 杂项
# --------------------------------------------------------------------------- #
def _parse_args(argv: Optional[List[str]]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="每日经济形势简报机器人")
    parser.add_argument("--demo", action="store_true", help="用本地样例数据离线跑一遍")
    parser.add_argument("--send", action="store_true", help="演示模式下也真正推送（默认不推）")
    parser.add_argument("--dry-run", action="store_true", help="只生成文件，不推送")
    parser.add_argument("--publish", action="store_true", help="生成 docs/ 网页存档")
    parser.add_argument("--selftest", action="store_true", help="逐个数据源自检")
    parser.add_argument("--config", default="config.json", help="配置文件路径")
    return parser.parse_args(argv)


def _pages_url(date_str: str) -> str:
    base = (os.environ.get("PAGES_URL") or "").strip().rstrip("/")
    if not base:
        return ""
    return f"{base}/{date_str}.html"


def _write(path: str, content: str) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)


def _rel(path: str) -> str:
    return os.path.relpath(path, ROOT).replace("\\", "/")


def _force_utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001 - CI 里要把完整堆栈打出来
        traceback.print_exc()
        sys.exit(1)
