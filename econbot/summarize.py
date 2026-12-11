"""生成简报文字：优先用大模型，没配 Key 或调用失败时自动降级为规则模板。"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional

from . import http
from .model import Briefing, Indicator, Quote, Snapshot


def summarize(snap: Snapshot, cfg: Dict[str, Any]) -> Briefing:
    if _llm_enabled():
        try:
            return _summarize_with_llm(snap, cfg)
        except Exception as exc:  # noqa: BLE001 - 任何异常都优雅降级
            http.log_warning(f"大模型摘要失败，已改用规则模板：{exc}")
    return _summarize_with_rules(snap, cfg)


# --------------------------------------------------------------------------- #
# 规则模板
# --------------------------------------------------------------------------- #
def _summarize_with_rules(snap: Snapshot, cfg: Dict[str, Any]) -> Briefing:
    us_group = _group_quotes(snap, "美股")
    cn_group = _group_quotes(snap, "A股")
    spx = _pick(snap, "标普500")
    sse = _pick(snap, "上证指数")

    # 一句话总览
    headline = ""
    if us_group and cn_group:
        headline = f"隔夜美股{_trend_word(us_group)}、A股{_trend_word(cn_group, cn=True)}"
    elif us_group:
        headline = f"隔夜美股{_trend_word(us_group)}"
    elif cn_group:
        headline = f"A股{_trend_word(cn_group, cn=True)}"
    macro_lead = _macro_lead(snap.china)
    if macro_lead:
        headline = f"{headline}；{macro_lead}" if headline else macro_lead
    if not headline:
        headline = "今日数据源暂时不足，以下为仅能获取到的信息"

    # 核心要点
    points: List[str] = []
    if cn_group:
        points.append("A股/港股：" + _quote_line(cn_group))
    if us_group:
        points.append("隔夜美股：" + _quote_line(us_group))
    sector_line = _sector_line(snap)
    if sector_line:
        points.append("行业板块：" + sector_line)
    fx = _pick(snap, "人民币")
    dxy = _pick(snap, "美元指数")
    oil = _pick(snap, "原油")
    gold = _pick(snap, "黄金")
    if fx or dxy or oil or gold:
        parts = []
        for item in (fx, dxy, oil, gold):
            if item:
                parts.append(f"{_short(item.label)} {item.fmt_value()}（{item.fmt_change()}）")
        points.append("汇率商品：" + "，".join(parts))
    cn_line = _indicator_line(snap.china)
    if cn_line:
        points.append("国内宏观：" + cn_line)
    us_line = _indicator_line(snap.us)
    if us_line:
        points.append("海外宏观：" + us_line)

    # 市场解读
    read = _market_read(snap, spx, sse)
    watch = list(cfg.get("watch_today") or [])
    if not watch:
        watch = [
            "国内关注央行公开市场操作与资金面变化",
            "海外关注美联储官员表态及今晚公布的经济数据（以实际日程为准）",
        ]
    return Briefing(
        headline=headline.strip("；"),
        key_points=points[:6],
        market_read=read,
        watch_today=watch,
        conclusion=_conclusion(snap, watch),
    )


def _conclusion(snap: Snapshot, watch: List[str]) -> str:
    """收尾总结：把盘面、外部变量、板块结构归纳成 3–4 句判断 + 一个风险点。"""
    sentences: List[str] = []

    cn_avg = _avg_pct(_group_quotes(snap, "A股"))
    us_avg = _avg_pct(_group_quotes(snap, "美股"))
    gainers = [s for s in snap.sectors if s.kind == "领涨"]
    losers = [s for s in snap.sectors if s.kind == "领跌"]

    # 1. 盘面与结构
    if cn_avg is not None:
        direction = "回落" if cn_avg < 0 else "上涨"
        text = f"今天A股整体{direction}（主要指数平均{cn_avg:+.2f}%）"
        if gainers and cn_avg < 0:
            names = "、".join(s.name for s in gainers[:2])
            text += f"，但{names}等方向逆势活跃，指数与个股明显分化"
        elif losers and cn_avg > 0:
            names = "、".join(s.name for s in losers[:2])
            text += f"，{names}等方向逆势下跌"
        sentences.append(text + "。")

    # 2. 外部变量
    external: List[str] = []
    if us_avg is not None:
        external.append(f"隔夜美股平均{us_avg:+.2f}%")
    ten_year = _indicator(snap.us, "10年期")
    if ten_year:
        external.append(f"美债10年期 {ten_year.fmt_value()}{_change_suffix(ten_year)}")
    oil = _pick(snap, "原油")
    if oil:
        external.append(f"WTI原油{oil.fmt_change()}")
    if external:
        sentences.append("外部看，" + "、".join(external) + "。")

    # 3. 判断
    judgement: List[str] = []
    policy_hit = any(
        word in (item.title + item.summary)
        for item in snap.news
        for word in ("中央经济工作会议", "政治局", "国常会", "降准", "降息", "稳增长")
    )
    if policy_hit:
        judgement.append("政策仍是当前最确定的支撑")
    if us_avg is not None and us_avg <= -2:
        judgement.append("海外风险偏好的修复需要时间")
    if ten_year and (ten_year.change() or 0) > 0:
        judgement.append("长端利率上行对高估值资产形成压制")
    if oil and (oil.change_pct or 0) <= -3:
        judgement.append("油价快速回落有助于缓解输入型通胀")
    if cn_avg is not None and abs(cn_avg) < 0.3 and gainers:
        judgement.append("指数级别机会有限，短期更像结构性行情")
    if judgement:
        sentences.append("综合看，" + "；".join(judgement[:3]) + "。")

    # 4. 风险点
    risks: List[str] = []
    if us_avg is not None and us_avg <= -2:
        risks.append("海外市场继续走弱")
    if gainers:
        names = "、".join(s.name for s in gainers[:2])
        risks.append(f"{names}等强势方向连涨后的获利回吐")
    if ten_year and (ten_year.change() or 0) > 0:
        risks.append("美债利率继续上行")
    if risks:
        sentences.append("需要留意的风险是" + "、".join(risks[:2]) + "。")

    return "".join(sentences) or "今天信息不足，暂不给出方向性判断，建议以官方数据为准。"


def _sector_line(snap: Snapshot) -> str:
    gainers = [s for s in snap.sectors if s.kind == "领涨"][:3]
    losers = [s for s in snap.sectors if s.kind == "领跌"][:2]
    seg = []
    if gainers:
        seg.append("领涨 " + "、".join(f"{s.name} {s.fmt_change()}" for s in gainers))
    if losers:
        seg.append("领跌 " + "、".join(f"{s.name} {s.fmt_change()}" for s in losers))
    return "；".join(seg)


def _market_read(snap: Snapshot, spx: Optional[Quote], sse: Optional[Quote]) -> str:
    sentences: List[str] = []

    us_avg = _avg_pct(_group_quotes(snap, "美股"))
    cn_avg = _avg_pct(_group_quotes(snap, "A股"))
    if us_avg is not None and cn_avg is not None:
        tone = "回暖" if us_avg > 0 and cn_avg > 0 else "承压" if us_avg < 0 and cn_avg < 0 else "分化"
        sentences.append(
            f"风险偏好{tone}：隔夜美股平均{us_avg:+.2f}%，A股平均{cn_avg:+.2f}%，"
            f"两地资金情绪明显{_mood(us_avg + cn_avg)}。"
        )
    elif us_avg is not None:
        sentences.append(f"隔夜美股平均{us_avg:+.2f}%，海外风险偏好{_mood(us_avg)}。")

    ten_year = _indicator(snap.us, "10年期")
    dxy = _pick(snap, "美元指数")
    cny = _pick(snap, "人民币")
    rate_bits = []
    if ten_year:
        rate_bits.append(f"美债10年期 {ten_year.fmt_value()}{_change_suffix(ten_year)}")
    if dxy:
        rate_bits.append(f"美元指数 {dxy.fmt_value()}（{dxy.fmt_change()}）")
    if cny:
        rate_bits.append(f"离岸人民币 {cny.fmt_value()}（{cny.fmt_change()}）")
    if rate_bits:
        tail = ""
        if dxy and dxy.up and cny and cny.down:
            tail = "美元走强通常压制新兴市场估值与外资流入。"
        elif dxy and dxy.down and cny and cny.up:
            tail = "美元回落、人民币偏强，对国内风险资产相对友好。"
        sentences.append("，".join(rate_bits) + "。" + tail)

    oil = _pick(snap, "原油")
    gold = _pick(snap, "黄金")
    commodity_bits = []
    if oil:
        commodity_bits.append(f"WTI原油 {oil.fmt_value()}（{oil.fmt_change()}）")
    if gold:
        commodity_bits.append(f"COMEX黄金 {gold.fmt_value()}（{gold.fmt_change()}）")
    if commodity_bits:
        tail = ""
        if oil and oil.down and abs(oil.change_pct or 0) >= 3:
            tail = "油价大幅回落有助于缓解输入型通胀压力。"
        if gold and gold.up:
            tail += "金价走高说明避险需求仍在。"
        sentences.append("，".join(commodity_bits) + "。" + tail)

    sector_up = [f"{s.name} {s.fmt_change()}" for s in snap.sectors if s.kind == "领涨"][:2]
    sector_down = [f"{s.name} {s.fmt_change()}" for s in snap.sectors if s.kind == "领跌"][:1]
    if sector_up:
        text = "板块层面，" + "、".join(sector_up) + " 领涨"
        if sector_down:
            text += "，" + "、".join(sector_down) + " 领跌"
        sentences.append(text + "，指数与板块内部分化明显。")

    return "".join(sentences) or "今日数据不足以形成有效判断，建议以官方发布为准。"


# --------------------------------------------------------------------------- #
# 大模型
# --------------------------------------------------------------------------- #
def _llm_enabled() -> bool:
    return bool(os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY"))


def _summarize_with_llm(snap: Snapshot, cfg: Dict[str, Any]) -> Briefing:
    api_key = os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY") or ""
    base = (os.environ.get("LLM_BASE_URL") or "https://api.deepseek.com/v1").rstrip("/")
    model = os.environ.get("LLM_MODEL") or "deepseek-chat"

    system = (
        "你是一名严谨的宏观策略分析师，为个人投资者写每日经济形势简报。"
        "只依据给定数据下判断，不编造数字与事件；语言简洁、口语化、不使用套话。"
        "只输出 JSON，不要输出 Markdown 代码块或任何解释。"
    )
    user = (
        "以下是今天采集到的数据，请生成简报文字：\n"
        f"{_data_block(snap)}\n"
        "输出 JSON，字段如下：\n"
        '{"headline": "40字以内的一句话总览", '
        '"key_points": ["3到5条核心要点，每条60字以内"], '
        '"market_read": "2到3句话的解读，说明风险偏好、利率汇率、大宗商品、板块轮动四条线索", '
        '"watch_today": ["1到3条今日需要关注的事项，没有确切日程时写需要留意的方向"], '
        '"conclusion": "3到4句话的总结：先讲盘面与结构，再讲外部变量，最后给出一个判断和一个风险点"}'
    )
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": 0.3,
        "response_format": {"type": "json_object"},
    }
    resp = http.post_json(
        f"{base}/chat/completions",
        payload,
        headers={"Authorization": f"Bearer {api_key}"},
    )
    content = resp["choices"][0]["message"]["content"]
    data = _loads_json(content)
    headline = str(data.get("headline", "")).strip()
    if not headline:
        raise ValueError("大模型未返回 headline")
    points = [str(x).strip() for x in data.get("key_points", []) if str(x).strip()]
    watch = [str(x).strip() for x in data.get("watch_today", []) if str(x).strip()]
    conclusion = str(data.get("conclusion", "")).strip()
    fallback = _summarize_with_rules(snap, cfg)
    return Briefing(
        headline=headline,
        key_points=points[:6] or fallback.key_points,
        market_read=str(data.get("market_read", "")).strip() or fallback.market_read,
        watch_today=watch[:3] or list(cfg.get("watch_today") or []),
        conclusion=conclusion or fallback.conclusion,
        generated_by="llm",
    )


def _loads_json(text: str) -> Dict[str, Any]:
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.MULTILINE).strip()
    return json.loads(text)


def _data_block(snap: Snapshot) -> str:
    lines: List[str] = ["【行情】"]
    for group, quotes in snap.groups():
        lines.append(
            f"{group}：" + "；".join(f"{q.label} {q.fmt_value()} {q.fmt_change()}" for q in quotes)
        )
    if snap.sectors:
        gainers = "、".join(
            f"{s.name} {s.fmt_change()}（主力{s.fmt_inflow()}）"
            for s in snap.sectors
            if s.kind == "领涨"
        )
        losers = "、".join(
            f"{s.name} {s.fmt_change()}" for s in snap.sectors if s.kind == "领跌"
        )
        lines.append(f"【行业板块】领涨：{gainers}；领跌：{losers}")
    if snap.china:
        lines.append("【国内宏观】" + _indicator_line(snap.china))
    if snap.us:
        lines.append("【海外宏观】" + _indicator_line(snap.us))
    if snap.news:
        lines.append("【要闻】")
        for i, item in enumerate(snap.news, 1):
            lines.append(f"{i}. {item.title}（{item.source}）{item.summary[:80]}")
    if snap.people:
        lines.append("【大佬动态】")
        for i, item in enumerate(snap.people, 1):
            lines.append(f"{i}. {item.title}（{item.source}）")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# 小工具
# --------------------------------------------------------------------------- #
def _pick(snap: Snapshot, label: str) -> Optional[Quote]:
    items = [q for q in snap.quotes if label in q.label]
    if not items:
        items = [q for q in snap.quotes if label in q.group]
    return items[0] if items else None


def _indicator(items: List[Indicator], label_part: str) -> Optional[Indicator]:
    for item in items:
        if label_part in item.label:
            return item
    return None


def _group_quotes(snap: Snapshot, group_part: str) -> List[Quote]:
    return [q for q in snap.quotes if group_part in q.group]


def _avg_pct(quotes: List[Quote]) -> Optional[float]:
    values = [q.change_pct for q in quotes if q.change_pct is not None]
    if not values:
        return None
    return sum(values) / len(values)


def _trend_word(quotes: List[Quote], cn: bool = False) -> str:
    values = [q.change_pct for q in quotes if q.change_pct is not None]
    if not values:
        return "持平"
    if all(v > 0 for v in values):
        return "全线上涨" if cn else "普涨"
    if all(v < 0 for v in values):
        return "全线走弱" if cn else "普跌"
    avg = sum(values) / len(values)
    if abs(avg) < 0.2:
        return "涨跌互现"
    return ("小幅收涨" if avg > 0 else "小幅收跌")


def _mood(value: float) -> str:
    if value <= -2:
        return "偏谨慎"
    if value <= -0.5:
        return "偏弱"
    if value >= 2:
        return "偏乐观"
    if value >= 0.5:
        return "偏暖"
    return "中性"


def _short(label: str) -> str:
    return (
        label.replace("美元兑离岸人民币", "离岸人民币")
        .replace("COMEX", "")
        .replace("美元指数", "美元指数")
        .strip()
    )


def _quote_line(quotes: List[Quote]) -> str:
    return "，".join(f"{q.label} {q.fmt_value()}（{q.fmt_change()}）" for q in quotes[:3])


def _indicator_line(items: List[Indicator]) -> str:
    parts = []
    for item in items[:4]:
        period = f"{item.period} " if item.period else ""
        parts.append(f"{period}{item.label} {item.fmt_value()}{_change_suffix(item)}")
    return "，".join(parts)


def _change_suffix(item: Indicator) -> str:
    change = item.change()
    if change is None or abs(change) < 0.005:
        return ""
    if item.change_unit == "bp":
        return f"（{change * 100:+.0f}bp）"
    if item.change_unit == "pp":
        return f"（{change:+.1f}个百分点）"
    if item.change_unit:
        return f"（{change:+.1f}{item.change_unit}）"
    return ""


def _macro_lead(items: List[Indicator]) -> str:
    cpi = _indicator(items, "CPI")
    pmi = _indicator(items, "PMI")
    if cpi and pmi and cpi.period == pmi.period:
        return f"{cpi.period} CPI 同比 {cpi.fmt_value()}、制造业PMI {pmi.fmt_value()}"
    bits = []
    if cpi:
        bits.append(f"{cpi.period} CPI 同比 {cpi.fmt_value()}")
    if pmi:
        bits.append(f"{pmi.period} 制造业PMI {pmi.fmt_value()}")
    return "、".join(bits)
