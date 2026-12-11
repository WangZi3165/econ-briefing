"""渲染：Markdown（存档）、HTML（网页/邮件）、Webhook 文本。"""

from __future__ import annotations

import html
from datetime import datetime
from typing import List, Optional, Sequence, Tuple

from .model import Briefing, Indicator, Sector, Snapshot

WEEKDAYS = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]

CSS = """
:root{--bg:#f5f6f8;--card:#fff;--fg:#16181d;--muted:#6b7280;--line:#e6e8ee;
--up:#c8332f;--down:#1f8a5c;--accent:#1f4fd8}
@media (prefers-color-scheme:dark){:root{--bg:#0f1115;--card:#171a21;--fg:#e8eaef;
--muted:#98a0ae;--line:#262b36;--up:#ff6b6b;--down:#4ade80;--accent:#7aa2ff}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);
font:16px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC",
"Hiragino Sans GB","Microsoft YaHei",sans-serif;
-webkit-font-smoothing:antialiased}
main{max-width:720px;margin:0 auto;padding:28px 18px 56px}
.kicker{color:var(--accent);font-size:13px;letter-spacing:.12em;font-weight:600}
h1{font-size:26px;margin:6px 0 4px;letter-spacing:-.01em}
.meta{color:var(--muted);font-size:13px;margin:0}
section{background:var(--card);border:1px solid var(--line);border-radius:14px;
padding:18px 20px;margin-top:16px}
h2{font-size:15px;margin:0 0 12px;color:var(--muted);font-weight:600;
letter-spacing:.06em}
h3{font-size:14px;margin:16px 0 6px;color:var(--muted);font-weight:600}
h3:first-of-type{margin-top:0}
.lead{margin-top:18px;padding:20px 20px;border-left:4px solid var(--accent)}
.lead p{margin:0;font-size:19px;font-weight:600;line-height:1.55}
.read p{margin:0;color:var(--fg)}
.conclusion{border-left:4px solid var(--accent)}
ul,ol{margin:0;padding-left:20px}
li{margin:6px 0}
table{width:100%;border-collapse:collapse;font-size:15px}
td{padding:7px 0;border-bottom:1px solid var(--line);vertical-align:baseline}
tr:last-child td{border-bottom:0}
td.v{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
td.c{text-align:right;width:88px;font-variant-numeric:tabular-nums;white-space:nowrap}
.up{color:var(--up)}.down{color:var(--down)}.flat{color:var(--muted)}
.news a{color:var(--fg);text-decoration:none;font-weight:550}
.news a:hover{color:var(--accent);text-decoration:underline}
.news .src{display:block;color:var(--muted);font-size:12px;margin-top:2px}
.news .sum{color:var(--muted);font-size:13px;margin:4px 0 0}
.notice{background:#fff8e6;color:#8a5a00;border:1px solid #f2e0b5;
border-radius:12px;padding:12px 16px;font-size:13px;margin-top:16px}
@media (prefers-color-scheme:dark){.notice{background:#2a2312;color:#f0c876;
border-color:#4a3d1a}}
footer{color:var(--muted);font-size:12px;margin-top:26px;line-height:1.7}
footer a{color:var(--muted)}
.badge{display:inline-block;font-size:11px;padding:1px 7px;border-radius:999px;
background:var(--line);color:var(--muted);margin-left:6px;vertical-align:2px}
"""

EMAIL_STYLE = {
    "body": "margin:0;padding:0;background:#f2f3f5;",
    "wrap": "width:100%;background:#f2f3f5;padding:24px 12px;",
    "card": "max-width:640px;margin:0 auto;background:#ffffff;border-radius:12px;"
    "padding:28px 28px 20px;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',"
    "'PingFang SC','Microsoft YaHei',sans-serif;color:#16181d;font-size:15px;"
    "line-height:1.65;",
    "kicker": "color:#1f4fd8;font-size:12px;letter-spacing:2px;font-weight:600;",
    "h1": "font-size:22px;margin:6px 0 4px;color:#16181d;",
    "meta": "color:#6b7280;font-size:12px;margin:0 0 18px;",
    "lead": "background:#f3f6ff;border-left:3px solid #1f4fd8;padding:14px 16px;"
    "font-size:17px;font-weight:600;margin:0 0 20px;",
    "h2": "font-size:13px;color:#6b7280;letter-spacing:1px;margin:24px 0 8px;"
    "text-transform:uppercase;",
    "td": "padding:6px 0;border-bottom:1px solid #eef0f4;",
    "tdnum": "padding:6px 0;border-bottom:1px solid #eef0f4;text-align:right;"
    "white-space:nowrap;",
    "footer": "color:#9aa1ad;font-size:12px;margin-top:24px;line-height:1.7;",
}


# --------------------------------------------------------------------------- #
# 公共片段
# --------------------------------------------------------------------------- #
def _cn_date(dt: datetime) -> str:
    return f"{dt.year}年{dt.month}月{dt.day}日 {WEEKDAYS[dt.weekday()]}"


def _cls(change: Optional[float]) -> str:
    if change is None or change == 0:
        return "flat"
    return "up" if change > 0 else "down"


def _indicator_change_text(item: Indicator) -> str:
    change = item.change()
    if change is None or abs(change) < 0.005:
        return ""
    if item.change_unit == "bp":
        return f"{change * 100:+.0f}bp"
    if item.change_unit == "pp":
        return f"{change:+.1f}个百分点"
    if item.change_unit:
        return f"{change:+.1f}{item.change_unit}"
    return f"{change:+.{item.decimals}f}{item.unit}"


def _news_time(text: str) -> str:
    return text[5:16] if len(text) >= 16 else text


def _md_indicator(item: Indicator) -> str:
    change = _indicator_change_text(item)
    suffix = f"（{change}）" if change else ""
    period = f"{item.period} " if item.period else ""
    return f"- {period}{item.label} {item.fmt_value()}{suffix}"


# --------------------------------------------------------------------------- #
# Markdown
# --------------------------------------------------------------------------- #
def render_markdown(snap: Snapshot, briefing: Briefing, title: str) -> str:
    lines: List[str] = []
    lines.append(f"# {title} · {snap.generated_at.strftime('%Y-%m-%d')}")
    lines.append("")
    if snap.demo:
        lines.append("> ⚠️ 演示数据：本地样例离线渲染，数字不是实时行情。")
        lines.append("")
    lines.append(f"> {briefing.headline}")
    lines.append("")
    lines.append(briefing.market_read)
    lines.append("")
    lines.append("## 核心要点")
    for point in briefing.key_points:
        lines.append(f"- {point}")
    lines.append("")
    lines.append("## 市场行情")
    for group, quotes in snap.groups():
        lines.append(f"### {group}")
        for q in quotes:
            lines.append(f"- {q.label} {q.fmt_value()}（{q.fmt_change()}）")
        lines.append("")
    if snap.sectors:
        lines.append("## 行业板块")
        for kind in ("领涨", "领跌"):
            group = [s for s in snap.sectors if s.kind == kind]
            if not group:
                continue
            lines.append(f"### {kind}")
            for sector in group:
                inflow = f"（主力{sector.fmt_inflow()}）" if sector.fmt_inflow() else ""
                lines.append(f"- {sector.name} {sector.fmt_change()}{inflow}")
        lines.append("")
    if snap.china:
        lines.append("## 国内宏观")
        for item in snap.china:
            lines.append(_md_indicator(item))
        lines.append("")
    if snap.us:
        lines.append("## 海外宏观")
        for item in snap.us:
            lines.append(_md_indicator(item))
        lines.append("")
    if snap.news:
        lines.append("## 要闻")
        for i, item in enumerate(snap.news, 1):
            lines.append(f"{i}. [{item.title}]({item.url}) — {item.source}")
        lines.append("")
    if snap.people:
        lines.append("## 大佬动态")
        for item in snap.people:
            lines.append(f"- [{item.title}]({item.url}) — {item.source}")
        lines.append("")
    if briefing.watch_today:
        lines.append("## 今日关注")
        for item in briefing.watch_today:
            lines.append(f"- {item}")
        lines.append("")
    if briefing.conclusion:
        lines.append("## 总结")
        lines.append(briefing.conclusion)
        lines.append("")
    if snap.warnings:
        lines.append("## 数据说明")
        for item in snap.warnings:
            lines.append(f"- {item}")
        lines.append("")
    lines.append("---")
    lines.append(_disclaimer())
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# 网页 HTML
# --------------------------------------------------------------------------- #
def render_html(
    snap: Snapshot,
    briefing: Briefing,
    title: str,
    archive: Optional[Sequence[Tuple[str, str]]] = None,
) -> str:
    e = html.escape
    parts: List[str] = []
    parts.append("<!DOCTYPE html>")
    parts.append('<html lang="zh-CN"><head><meta charset="utf-8">')
    parts.append('<meta name="viewport" content="width=device-width,initial-scale=1">')
    parts.append(f"<title>{e(title)} · {snap.generated_at:%Y-%m-%d}</title>")
    parts.append("<style>" + CSS + "</style></head><body><main>")

    parts.append('<header><div class="kicker">DAILY ECONOMY BRIEF</div>')
    parts.append(f"<h1>{e(title)}</h1>")
    parts.append(
        f'<p class="meta">{_cn_date(snap.generated_at)} · 数据截至 '
        f"{snap.generated_at:%H:%M} · 自动生成</p></header>"
    )

    if snap.demo:
        parts.append(
            '<div class="notice">演示模式：本页由本地样例数据渲染，用于检查排版与推送效果，'
            "数字不是实时行情。</div>"
        )
    if snap.warnings:
        parts.append('<div class="notice">' + "<br>".join(e(w) for w in snap.warnings) + "</div>")

    parts.append(f'<section class="lead"><p>{e(briefing.headline)}</p></section>')

    parts.append('<section class="read"><h2>解读</h2>')
    parts.append(f"<p>{e(briefing.market_read)}</p></section>")

    if briefing.key_points:
        parts.append('<section><h2>核心要点</h2><ul>')
        for point in briefing.key_points:
            parts.append(f"<li>{e(point)}</li>")
        parts.append("</ul></section>")

    if snap.quotes:
        parts.append('<section><h2>市场行情</h2>')
        for group, quotes in snap.groups():
            parts.append(f"<h3>{e(group)}</h3><table>")
            for q in quotes:
                parts.append(
                    "<tr>"
                    f"<td>{e(q.label)}</td>"
                    f'<td class="v">{e(q.fmt_value())}</td>'
                    f'<td class="c {_cls(q.change_pct)}">{e(q.fmt_change())}</td>'
                    "</tr>"
                )
            parts.append("</table>")
        parts.append("</section>")

    if snap.sectors:
        parts.append('<section><h2>行业产业</h2>' + _sector_table_html(snap.sectors) + "</section>")
    if snap.china:
        parts.append('<section><h2>国内宏观</h2>' + _macro_table_html(snap.china) + "</section>")
    if snap.us:
        parts.append('<section><h2>海外宏观</h2>' + _macro_table_html(snap.us) + "</section>")

    if snap.news:
        parts.append('<section><h2>要闻</h2><ol class="news">')
        for item in snap.news:
            link = (
                f'<a href="{e(item.url)}" target="_blank" rel="noopener">{e(item.title)}</a>'
                if item.url
                else e(item.title)
            )
            parts.append("<li>")
            parts.append(link)
            meta = " · ".join(x for x in (item.source, _news_time(item.time)) if x)
            if meta:
                parts.append(f'<span class="src">{e(meta)}</span>')
            if item.summary:
                parts.append(f'<p class="sum">{e(item.summary[:110])}</p>')
            parts.append("</li>")
        parts.append("</ol></section>")

    if snap.people:
        parts.append('<section><h2>大佬动态</h2><ol class="news">')
        for item in snap.people:
            link = (
                f'<a href="{e(item.url)}" target="_blank" rel="noopener">{e(item.title)}</a>'
                if item.url
                else e(item.title)
            )
            meta = " · ".join(x for x in (item.source, _news_time(item.time)) if x)
            parts.append(f'<li>{link}<span class="src">{e(meta)}</span></li>')
        parts.append("</ol></section>")

    if briefing.watch_today:
        parts.append('<section><h2>今日关注</h2><ul>')
        for item in briefing.watch_today:
            parts.append(f"<li>{e(item)}</li>")
        parts.append("</ul></section>")

    if briefing.conclusion:
        parts.append(
            '<section class="conclusion"><h2>总结</h2>'
            f"<p>{e(briefing.conclusion)}</p></section>"
        )

    parts.append("<footer>")
    parts.append("数据来源：东方财富（行情/宏观/新闻）、FRED（美国宏观）。")
    parts.append("摘要由" + ("大模型" if briefing.generated_by == "llm" else "规则模板") + "生成。")
    parts.append(f"<br>{e(_disclaimer())}")
    if archive:
        parts.append('<br>往期：' + " · ".join(
            f'<a href="{e(name)}">{e(label)}</a>' for name, label in archive[:14]
        ))
        parts.append(' · <a href="index.html">全部存档</a>')
    parts.append("</footer></main></body></html>")
    return "".join(parts)


def _sector_table_html(sectors: List[Sector]) -> str:
    rows: List[str] = []
    for kind in ("领涨", "领跌"):
        group = [s for s in sectors if s.kind == kind]
        if not group:
            continue
        rows.append(
            f'<tr><td colspan="3" style="color:var(--muted);font-size:13px;'
            f'padding-top:10px">{html.escape(kind)}</td></tr>'
        )
        for sector in group:
            rows.append(
                "<tr>"
                f"<td>{html.escape(sector.name)}</td>"
                f'<td class="v">{html.escape(sector.fmt_inflow())}</td>'
                f'<td class="c {_cls(sector.change_pct)}">{html.escape(sector.fmt_change())}</td>'
                "</tr>"
            )
    return "<table>" + "".join(rows) + "</table>"


def _macro_table_html(items: List[Indicator]) -> str:
    rows = []
    for item in items:
        change = item.change()
        rows.append(
            "<tr>"
            f"<td>{html.escape(item.label)}</td>"
            f"<td>{html.escape(item.period)}</td>"
            f'<td class="v">{html.escape(item.fmt_value())}</td>'
            f'<td class="c {_cls(change)}">{html.escape(_indicator_change_text(item))}</td>'
            "</tr>"
        )
    return "<table>" + "".join(rows) + "</table>"


# --------------------------------------------------------------------------- #
# 邮件 HTML（表格 + 内联样式，兼容各家邮箱）
# --------------------------------------------------------------------------- #
def render_email_html(snap: Snapshot, briefing: Briefing, title: str, url: str = "") -> str:
    e = html.escape
    s = EMAIL_STYLE
    out: List[str] = []
    out.append(f'<html><body style="{s["body"]}">')
    out.append(f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
               f'style="{s["wrap"]}"><tr><td align="center">')
    out.append(f'<table role="presentation" width="640" cellpadding="0" cellspacing="0" '
               f'style="{s["card"]}"><tr><td>')
    out.append(f'<div style="{s["kicker"]}">DAILY ECONOMY BRIEF</div>')
    out.append(f'<div style="{s["h1"]}">{e(title)}</div>')
    out.append(
        f'<div style="{s["meta"]}">{_cn_date(snap.generated_at)} · 数据截至 '
        f"{snap.generated_at:%H:%M}</div>"
    )
    out.append(f'<div style="{s["lead"]}">{e(briefing.headline)}</div>')

    out.append(f'<div style="{s["h2"]}">解读</div>')
    out.append(f"<p style=\"margin:0 0 4px;color:#16181d;\">{e(briefing.market_read)}</p>")

    if briefing.key_points:
        out.append(f'<div style="{s["h2"]}">核心要点</div><ul style="margin:0;padding-left:20px;">')
        for point in briefing.key_points:
            out.append(f'<li style="margin:6px 0;">{e(point)}</li>')
        out.append("</ul>")

    if snap.quotes:
        out.append(f'<div style="{s["h2"]}">市场行情</div>')
        out.append('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
                   'style="border-collapse:collapse;font-size:15px;">')
        for group, quotes in snap.groups():
            out.append(f'<tr><td colspan="3" style="padding:12px 0 4px;color:#9aa1ad;'
                       f'font-size:12px;">{e(group)}</td></tr>')
            for q in quotes:
                color = "#c8332f" if (q.change_pct or 0) > 0 else "#1f8a5c" \
                    if (q.change_pct or 0) < 0 else "#6b7280"
                out.append(
                    f'<tr><td style="{s["td"]}">{e(q.label)}</td>'
                    f'<td style="{s["tdnum"]}">{e(q.fmt_value())}</td>'
                    f'<td style="{s["tdnum"]}color:{color};width:80px;">{e(q.fmt_change())}</td></tr>'
                )
        out.append("</table>")

    if snap.sectors:
        out.append(f'<div style="{s["h2"]}">行业产业</div>')
        out.append('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
                   'style="border-collapse:collapse;font-size:15px;">')
        for kind in ("领涨", "领跌"):
            group = [x for x in snap.sectors if x.kind == kind]
            if not group:
                continue
            out.append(f'<tr><td colspan="3" style="padding:10px 0 2px;color:#9aa1ad;'
                       f'font-size:12px;">{e(kind)}</td></tr>')
            for sector in group:
                color = "#c8332f" if sector.change_pct > 0 else "#1f8a5c"
                out.append(
                    f'<tr><td style="{s["td"]}">{e(sector.name)}</td>'
                    f'<td style="{s["tdnum"]}">{e(sector.fmt_inflow())}</td>'
                    f'<td style="{s["tdnum"]}color:{color};width:80px;">'
                    f"{e(sector.fmt_change())}</td></tr>"
                )
        out.append("</table>")

    for label, items in (("国内宏观", snap.china), ("海外宏观", snap.us)):
        if not items:
            continue
        out.append(f'<div style="{s["h2"]}">{label}</div>')
        out.append('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
                   'style="border-collapse:collapse;font-size:15px;">')
        for item in items:
            change = item.change()
            color = "#c8332f" if (change or 0) > 0 else "#1f8a5c" if (change or 0) < 0 else "#6b7280"
            out.append(
                f'<tr><td style="{s["td"]}">{e(item.label)}'
                f'<span style="color:#9aa1ad;font-size:12px;"> {e(item.period)}</span></td>'
                f'<td style="{s["tdnum"]}">{e(item.fmt_value())}</td>'
                f'<td style="{s["tdnum"]}color:{color};width:80px;">'
                f"{e(_indicator_change_text(item))}</td></tr>"
            )
        out.append("</table>")

    if snap.news:
        out.append(f'<div style="{s["h2"]}">要闻</div>')
        for i, item in enumerate(snap.news, 1):
            title_html = (
                f'<a href="{e(item.url)}" style="color:#16181d;text-decoration:none;">'
                f"{e(item.title)}</a>"
                if item.url
                else e(item.title)
            )
            out.append(f'<p style="margin:10px 0 2px;font-weight:600;">{i}. {title_html}</p>')
            meta = " · ".join(x for x in (item.source, _news_time(item.time)) if x)
            out.append(f'<p style="margin:0;color:#9aa1ad;font-size:12px;">{e(meta)}</p>')

    if snap.people:
        out.append(f'<div style="{s["h2"]}">大佬动态</div>')
        for item in snap.people:
            title_html = (
                f'<a href="{e(item.url)}" style="color:#16181d;text-decoration:none;">'
                f"{e(item.title)}</a>"
                if item.url
                else e(item.title)
            )
            out.append(f'<p style="margin:10px 0 2px;font-weight:600;">{title_html}</p>')
            out.append(f'<p style="margin:0;color:#9aa1ad;font-size:12px;">{e(item.source)}</p>')

    if briefing.watch_today:
        out.append(f'<div style="{s["h2"]}">今日关注</div><ul style="margin:0;padding-left:20px;">')
        for item in briefing.watch_today:
            out.append(f'<li style="margin:6px 0;">{e(item)}</li>')
        out.append("</ul>")

    if briefing.conclusion:
        out.append(f'<div style="{s["h2"]}">总结</div>')
        out.append(
            '<div style="border-left:3px solid #1f4fd8;background:#f7f9ff;padding:12px 14px;'
            f'color:#16181d;">{e(briefing.conclusion)}</div>'
        )

    out.append(f'<div style="{s["footer"]}">')
    out.append(e(_disclaimer()))
    out.append("</div>")
    if url:
        out.append(f'<p style="margin:16px 0 0;"><a href="{e(url)}" '
                   f'style="color:#1f4fd8;">在浏览器中查看完整版 →</a></p>')
    if snap.warnings:
        out.append(f'<div style="{s["footer"]}">数据说明：' + e("；".join(snap.warnings)) + "</div>")
    out.append("</td></tr></table></td></tr></table></body></html>")
    return "".join(out)


# --------------------------------------------------------------------------- #
# Webhook 文本（飞书 / 企业微信 / 钉钉 通用 markdown）
# --------------------------------------------------------------------------- #
def render_webhook(snap: Snapshot, briefing: Briefing, title: str, url: str = "") -> str:
    lines = [f"**{title} · {snap.generated_at:%Y-%m-%d}**", ""]
    lines.append(briefing.headline)
    lines.append("")
    if briefing.key_points:
        lines.append("**核心要点**")
        lines.extend(f"- {p}" for p in briefing.key_points)
        lines.append("")
    lines.append("**市场**")
    for group, quotes in snap.groups():
        lines.append(f"> {group}")
        for q in quotes:
            arrow = "🔴" if (q.change_pct or 0) > 0 else "🟢" if (q.change_pct or 0) < 0 else "⚪"
            lines.append(f"> {arrow} {q.label} {q.fmt_value()} {q.fmt_change()}")
    lines.append("")
    if snap.sectors:
        lines.append("**行业板块**")
        for sector in snap.sectors:
            inflow = f" 主力{sector.fmt_inflow()}" if sector.fmt_inflow() else ""
            lines.append(f"- {sector.kind} {sector.name} {sector.fmt_change()}{inflow}")
        lines.append("")
    if snap.china:
        lines.append("**国内宏观**")
        for item in snap.china:
            lines.append(_md_indicator(item))
        lines.append("")
    if snap.us:
        lines.append("**海外宏观**")
        for item in snap.us:
            lines.append(_md_indicator(item))
        lines.append("")
    if snap.news:
        lines.append("**要闻**")
        for i, item in enumerate(snap.news[:5], 1):
            lines.append(f"{i}. [{item.title}]({item.url})" if item.url else f"{i}. {item.title}")
        lines.append("")
    if snap.people:
        lines.append("**大佬动态**")
        for item in snap.people:
            lines.append(f"- [{item.title}]({item.url})" if item.url else f"- {item.title}")
        lines.append("")
    if briefing.conclusion:
        lines.append("**总结**")
        lines.append(briefing.conclusion)
        lines.append("")
    if url:
        lines.append(f"[查看完整简报]({url})")
    lines.append("")
    lines.append("_自动生成，不构成投资建议_")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# 存档索引
# --------------------------------------------------------------------------- #
def render_index(entries: Sequence[Tuple[str, str]], title: str) -> str:
    e = html.escape
    parts = [
        "<!DOCTYPE html>",
        '<html lang="zh-CN"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        f"<title>{e(title)} · 存档</title>",
        "<style>" + CSS + "</style></head><body><main>",
        '<header><div class="kicker">ARCHIVE</div>',
        f"<h1>{e(title)} · 存档</h1>",
        '<p class="meta">每天一份，按日期倒序</p></header>',
        '<section><h2>往期简报</h2><ul class="news">',
    ]
    for name, label in entries:
        parts.append(f'<li><a href="{e(name)}">{e(label)}</a></li>')
    if not entries:
        parts.append("<li>还没有往期记录</li>")
    parts.append("</ul></section>")
    parts.append(f"<footer>{e(_disclaimer())}</footer></main></body></html>")
    return "".join(parts)


def _disclaimer() -> str:
    return (
        "本简报由程序自动整理，数据来自公开渠道，可能存在延迟或误差；"
        "内容仅供信息参考，不构成任何投资建议。"
    )
