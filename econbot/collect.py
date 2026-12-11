"""数据采集：行情、国内宏观、海外宏观、新闻。

每个板块独立 try/except，单个源挂掉不影响整份简报；
如果整块失败，会退回上一次成功快照的同类数据并标注「沿用上次」。
"""

from __future__ import annotations

import csv
import io
import re
import urllib.parse
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Dict, List, Optional

from . import http
from .model import Indicator, NewsItem, Quote, Sector, Snapshot

CN_TZ = timezone(timedelta(hours=8))

EM_QUOTE_HOSTS = [
    "https://push2.eastmoney.com",
    "https://push2delay.eastmoney.com",
]
EM_QUOTE_PATH = (
    "/api/qt/ulist.np/get"
    "?secids={secids}&fields=f1,f2,f3,f4,f12,f13,f14&ut=fa5fd1943c7b386f172d6893dbfba10b"
)
EM_DATA_URL = (
    "https://datacenter-web.eastmoney.com/api/data/v1/get"
    "?reportName={report}&columns=ALL&pageSize=3&sortColumns=REPORT_DATE&sortTypes=-1"
    "&source=WEB&client=WEB"
)
EM_NEWS_URL = (
    "https://np-listapi.eastmoney.com/comm/web/getNewsByColumns"
    "?client=web&biz=web_news_col&column={column}&order=1&needInteractData=0"
    "&page_index=1&page_size=30&req_trace={trace}"
)
SINA_NEWS_URL = (
    "https://feed.mix.sina.com.cn/api/roll/get?pageid=153&lid={lid}&num=30&page=1"
)
GOOGLE_NEWS_URL = (
    "https://news.google.com/rss/search?q={query}&hl=zh-CN&gl=CN&ceid=CN:zh-Hans"
)
EM_SECTOR_URL = (
    "https://push2.eastmoney.com/api/qt/clist/get"
    "?pn=1&pz={pz}&po={po}&np=1&fltt=2&invt=2&fid=f3&fs=m:90+t:2+f:!50"
    "&fields=f3,f12,f14,f62"
)
SINA_QUOTE_URL = "https://hq.sinajs.cn/list={symbols}"
FRED_CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}&cosd={cosd}"
TREASURY_URL = (
    "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
    "daily-treasury-rates.csv/{year}/all?type=daily_treasury_yield_curve"
    "&field_tdr_date_value={year}&page&_format=csv"
)


def now_cn() -> datetime:
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo("Asia/Shanghai"))
    except Exception:  # noqa: BLE001 - 缺 tzdata 时退回固定时区
        return datetime.now(CN_TZ)


# --------------------------------------------------------------------------- #
# 行情：东方财富为主，新浪为备用（两个域名互相独立，避免单一接口不可用）
# --------------------------------------------------------------------------- #
def fetch_quotes(cfg: Dict[str, Any]) -> List[Quote]:
    specs: List[Any] = []
    for group in cfg.get("market_groups", []):
        for item in group.get("items", []):
            if item.get("secid"):
                specs.append((group["name"], item))
    if not specs:
        return []

    found: Dict[str, Quote] = {}
    try:
        found.update(_quotes_eastmoney(specs))
    except Exception as exc:  # noqa: BLE001 - 落到新浪
        http.log_warning(
            f"东方财富行情不可用，已改用新浪行情：{exc}",
            brief="行情：东方财富接口不可用，已改用新浪行情",
        )

    missing = [spec for spec in specs if spec[1]["secid"].lower() not in found]
    if missing:
        try:
            found.update(_quotes_sina(missing))
        except Exception as exc:  # noqa: BLE001 - 两个源都挂才真的没有行情
            http.log_warning(
                f"新浪行情备用源也不可用：{exc}",
                brief="行情：两个行情源都不可用，本期缺少行情数据",
            )

    return [found[spec[1]["secid"].lower()] for spec in specs
            if spec[1]["secid"].lower() in found]


def _quotes_eastmoney(specs: List[Any]) -> Dict[str, Quote]:
    index: Dict[str, Dict[str, Any]] = {}
    secids: List[str] = []
    for group_name, item in specs:
        key = str(item["secid"]).lower()
        index[key] = {**item, "group": group_name}
        secids.append(str(item["secid"]))
    if not secids:
        return {}

    payload = _quote_payload(",".join(secids))
    diff = ((payload or {}).get("data") or {}).get("diff") or []
    quotes: Dict[str, Quote] = {}
    for row in diff:
        key = f"{row.get('f13')}.{row.get('f12')}".lower()
        meta = index.get(key)
        if not meta:
            continue
        price = _num(row.get("f2"))
        if price is None or price == 0:
            continue
        # 接口给的 f1 是价格缩放位数，展示位数可以单独在 config.json 里指定
        api_decimals = int(row.get("f1") or 2)
        decimals = int(meta.get("decimals", api_decimals))
        change_pct = _num(row.get("f3"))
        quotes[key] = Quote(
            group=meta["group"],
            label=meta.get("label") or str(row.get("f14") or key),
            value=price / (10 ** api_decimals),
            change_pct=None if change_pct is None else change_pct / 100.0,
            decimals=decimals,
        )
    return quotes


def _quote_payload(secids: str) -> Dict[str, Any]:
    """东方财富有多个行情接入点，任一可用即可。"""
    errors = []
    for host in EM_QUOTE_HOSTS:
        url = host + EM_QUOTE_PATH.format(secids=secids)
        try:
            payload = http.get_json(url, retries=1)
        except Exception as exc:  # noqa: BLE001 - 换下一个接入点
            errors.append(f"{host}: {exc}")
            continue
        if ((payload or {}).get("data") or {}).get("diff"):
            return payload
        errors.append(f"{host}: 未返回行情")
    raise http.HttpError("行情接口全部不可用 -> " + "；".join(errors))


def _quotes_sina(specs: List[Any]) -> Dict[str, Quote]:
    items = [(group_name, item) for group_name, item in specs if item.get("sina")]
    if not items:
        raise http.HttpError("没有配置新浪代码（config.json 的 sina 字段）")

    symbols = [item["sina"] for _, item in items]
    text = http.get_text(
        SINA_QUOTE_URL.format(symbols=",".join(symbols)),
        headers={"Referer": "https://finance.sina.com.cn/"},
        encoding="gbk",
    )
    raw_map = dict(re.findall(r'var hq_str_([^=]+)="([^"]*)"', text))
    out: Dict[str, Quote] = {}
    for group_name, item in items:
        raw = raw_map.get(item["sina"], "")
        if not raw:
            continue
        quote = _parse_sina_quote(group_name, item, raw)
        if quote is not None:
            out[item["secid"].lower()] = quote
    return out


def _parse_sina_quote(group_name: str, item: Dict[str, Any], raw: str) -> Optional[Quote]:
    """新浪各品种的字段顺序不一样，按代码前缀分派。"""
    parts = raw.split(",")
    symbol = item["sina"]
    scale = float(item.get("sina_scale", 1) or 1)
    pct: Optional[float] = None
    prev: Optional[float] = None
    try:
        if symbol.startswith(("sh", "sz")):
            # 名称,今开,昨收,当前,最高,最低,...
            prev, cur = float(parts[2]), float(parts[3])
        elif symbol.startswith("rt_hk"):
            # 代码,名称,今开,昨收,最高,最低,当前,涨跌,涨跌幅,...
            cur = float(parts[6])
            pct = float(parts[8])
        elif symbol.startswith("fx_") or symbol.startswith("DINIW"):
            # 时间,买价,卖价,昨收,成交量,...,当前,名称,...（美元指数 DINIW 同构）
            prev, cur = float(parts[3]), float(parts[8])
        elif symbol.startswith("hf_"):
            # 当前,?,买价,卖价,最高,最低,时间,昨收,今开,...
            prev, cur = float(parts[7]), float(parts[0])
        elif symbol.startswith("gb_"):
            # 名称,当前,涨跌幅,时间,涨跌,...
            cur = float(parts[1])
            pct = float(parts[2])
        else:
            return None
    except (IndexError, ValueError):
        return None

    if not cur:
        return None
    if pct is None:
        if not prev:
            return None
        pct = (cur / prev - 1.0) * 100.0
    return Quote(
        group=group_name,
        label=item.get("label") or symbol,
        value=cur * scale,
        change_pct=pct,
        decimals=int(item.get("decimals", 2)),
    )


# --------------------------------------------------------------------------- #
# 行业板块
# --------------------------------------------------------------------------- #
def fetch_sectors(cfg: Dict[str, Any]) -> List[Sector]:
    conf = cfg.get("sectors") or {}
    if conf.get("enabled") is False:
        return []
    top_n = int(conf.get("top", 4))
    bottom_n = int(conf.get("bottom", 3))

    out: List[Sector] = []
    try:
        out.extend(_sector_rows(po=1, pz=top_n + 2, kind="领涨"))
    except Exception as exc:  # noqa: BLE001
        http.log_detail(f"领涨板块获取失败: {exc}")
    try:
        out.extend(_sector_rows(po=0, pz=bottom_n + 2, kind="领跌"))
    except Exception as exc:  # noqa: BLE001
        http.log_detail(f"领跌板块获取失败: {exc}")

    gainers = [s for s in out if s.kind == "领涨" and s.change_pct > 0][:top_n]
    losers = [s for s in out if s.kind == "领跌" and s.change_pct < 0][:bottom_n]
    if not gainers and not losers:
        http.log_warning("行业板块数据获取失败", brief="行业产业：板块行情本期未取到")
    return gainers + losers


def _sector_rows(po: int, pz: int, kind: str) -> List[Sector]:
    payload = http.get_json(EM_SECTOR_URL.format(pz=pz, po=po))
    rows = ((payload or {}).get("data") or {}).get("diff") or []
    sectors: List[Sector] = []
    for row in rows:
        name = row.get("f14")
        pct = _num(row.get("f3"))
        if not name or pct is None:
            continue
        inflow = _num(row.get("f62"))
        sectors.append(
            Sector(
                name=str(name),
                change_pct=float(pct),
                net_inflow_yi=None if inflow is None else inflow / 1e8,
                kind=kind,
            )
        )
    return sectors


# --------------------------------------------------------------------------- #
# 国内宏观
# --------------------------------------------------------------------------- #
def fetch_china_macro(cfg: Dict[str, Any]) -> List[Indicator]:
    out: List[Indicator] = []
    failed: List[str] = []
    for item in cfg.get("china_macro", []):
        try:
            payload = http.get_json(EM_DATA_URL.format(report=item["report"]))
            rows = ((payload or {}).get("result") or {}).get("data") or []
            if not rows:
                raise http.HttpError(f"{item['report']} 返回为空")
            field = item["field"]
            latest, prev = rows[0], rows[1] if len(rows) > 1 else {}
            value = _num(latest.get(field))
            if value is None:
                raise http.HttpError(f"{item['report']}.{field} 无数据")
            out.append(
                Indicator(
                    label=item["label"],
                    value=float(value),
                    unit=item.get("unit", ""),
                    period=_cn_period(latest.get("REPORT_DATE") or latest.get("TIME") or ""),
                    prev_value=_num(prev.get(field)),
                    source="东方财富数据中心",
                    decimals=int(item.get("decimals", 2)),
                    change_unit=item.get("change_unit", ""),
                )
            )
        except Exception as exc:  # noqa: BLE001
            failed.append(item["label"])
            http.log_detail(f"国内指标 {item['label']} 获取失败: {exc}")
    if failed:
        http.log_warning(
            f"国内宏观 {len(failed)} 项获取失败: {'、'.join(failed)}",
            brief=f"国内宏观：{'、'.join(failed)} 本期未取到",
        )
    return out


# --------------------------------------------------------------------------- #
# 海外宏观（FRED，免 Key）
# --------------------------------------------------------------------------- #
def fetch_us_macro(cfg: Dict[str, Any]) -> List[Indicator]:
    out: List[Indicator] = []
    failed: List[str] = []
    cosd = (now_cn() - timedelta(days=800)).strftime("%Y-%m-%d")
    fred_down = False
    for item in cfg.get("us_macro", []):
        try:
            if fred_down:
                # FRED 一旦判定不通就不再逐个重试，省下几十秒
                raise http.HttpError("FRED 判定不可用，跳过")
            text = http.get_text(
                FRED_CSV_URL.format(series=item["series"], cosd=cosd), timeout=20
            )
            rows = _parse_fred_csv(text)
            if len(rows) < 2:
                raise http.HttpError(f"FRED {item['series']} 数据不足")
            last_date, last_value = rows[-1]
            transform = item.get("transform", "level")
            prev_value: Optional[float]
            if transform == "yoy":
                ref_value = _value_before(rows, last_date - timedelta(days=365))
                if not ref_value:
                    raise http.HttpError(f"FRED {item['series']} 缺少同比基期")
                value = (last_value / ref_value - 1.0) * 100.0
                prev_value = None
            elif transform == "diff":
                divisor = float(item.get("divisor", 1) or 1)
                value = (last_value - rows[-2][1]) / divisor
                prev_value = None
            else:
                value = last_value
                prev_value = rows[-2][1]
            out.append(
                Indicator(
                    label=item["label"],
                    value=round(value, 4),
                    unit=item.get("unit", ""),
                    period=_fred_period(last_date),
                    prev_value=prev_value,
                    source="FRED",
                    decimals=int(item.get("decimals", 2)),
                    change_unit=item.get("change_unit", ""),
                )
            )
        except Exception as exc:  # noqa: BLE001
            http.log_detail(f"海外指标 {item['label']} 获取失败: {exc}")
            fallback = _fallback_us_indicator(item)
            if fallback is not None:
                out.append(fallback)
            else:
                failed.append(item["label"])
                fred_down = True
    if failed:
        http.log_warning(
            f"海外宏观 {len(failed)} 项获取失败: {'、'.join(failed)}",
            brief=f"海外宏观：{'、'.join(failed)} 本期未取到（FRED 数据源不可达）",
        )
    return out


def _fallback_us_indicator(item: Dict[str, Any]) -> Optional[Indicator]:
    """FRED 不通时的替补：美国财政部官方收益率曲线。"""
    if item.get("fallback") != "treasury":
        return None
    try:
        rows = _treasury_rows()
    except Exception as exc:  # noqa: BLE001
        http.log_detail(f"财政部数据也不可用: {exc}")
        return None
    if len(rows) < 2:
        return None
    (date, curve), (prev_date, prev_curve) = rows[0], rows[1]
    tenor = item.get("tenor", "10 Yr")
    if tenor not in curve:
        return None
    return Indicator(
        label=item["label"],
        value=curve[tenor],
        unit=item.get("unit", "%"),
        period=date.strftime("%Y-%m-%d"),
        prev_value=prev_curve.get(tenor),
        source="美国财政部",
        decimals=int(item.get("decimals", 2)),
        change_unit=item.get("change_unit", "bp"),
    )


def _treasury_rows():
    """返回 [(date, {"10 Yr": 4.93, ...}), ...]，按日期从新到旧。"""
    year = now_cn().year
    text = http.get_text(TREASURY_URL.format(year=year), timeout=25)
    reader = csv.reader(io.StringIO(text))
    header = [cell.strip() for cell in next(reader)]
    rows = []
    for row in reader:
        if not row:
            continue
        try:
            date = datetime.strptime(row[0].strip(), "%m/%d/%Y").date()
        except ValueError:
            continue
        curve = {}
        for i, name in enumerate(header):
            if i == 0 or i >= len(row) or not name.endswith("Yr"):
                continue
            value = _num(row[i])
            if value is not None:
                curve[name] = float(value)
        if curve:
            rows.append((date, curve))
    rows.sort(key=lambda item: item[0], reverse=True)
    return rows


def _parse_fred_csv(text: str):
    rows = []
    reader = csv.reader(io.StringIO(text))
    for i, row in enumerate(reader):
        if i == 0 or len(row) < 2:
            continue
        try:
            date = datetime.strptime(row[0].strip()[:10], "%Y-%m-%d").date()
        except ValueError:
            continue
        value = _num(row[1])
        if value is None:
            continue
        rows.append((date, float(value)))
    return rows


def _value_before(rows, target) -> Optional[float]:
    candidate = None
    for date, value in rows:
        if date <= target:
            candidate = value
        else:
            break
    return candidate


# --------------------------------------------------------------------------- #
# 新闻
# --------------------------------------------------------------------------- #
def fetch_news(cfg: Dict[str, Any]) -> List[NewsItem]:
    return fetch_news_bundle(cfg)[0]


def fetch_news_bundle(cfg: Dict[str, Any]) -> Any:
    """返回 (要闻列表, 大佬动态列表)。"""
    window = int(cfg.get("news_window_hours", 30))
    since = now_cn() - timedelta(hours=window)
    collected: List[NewsItem] = []

    for source in cfg.get("news_sources", []):
        try:
            if source["type"] == "eastmoney":
                collected.extend(_news_eastmoney(source, since))
            elif source["type"] == "sina":
                collected.extend(_news_sina(source, since))
            elif source["type"] == "google":
                collected.extend(_news_google(source, since))
        except Exception as exc:  # noqa: BLE001
            http.log_detail(f"新闻源 {source.get('name', source['type'])} 获取失败: {exc}")

    if not collected:
        http.log_warning("所有新闻源都获取失败", brief="新闻：所有新闻源都不可用，本期没有要闻")

    deduped: List[NewsItem] = []
    seen = set()
    for item in sorted(collected, key=lambda x: x.time, reverse=True):
        key = re.sub(r"[\s【】\[\]（）()：:，,。.!！?？\"'“”]", "", item.title)[:40]
        if not key or key in seen:
            continue
        seen.add(key)
        item.tag = _tag(cfg, item.title + item.summary)
        deduped.append(item)

    # 尽量让中国/美国/全球都有代表，避免全是同一类
    picked: List[NewsItem] = []
    limit = int(cfg.get("max_news", 8))
    for tag in ("中国", "美国", "全球", ""):
        bucket = [n for n in deduped if n.tag == tag]
        for item in bucket:
            if len(picked) < limit and item not in picked:
                picked.append(item)
    for item in deduped:
        if len(picked) >= limit:
            break
        if item not in picked:
            picked.append(item)
    # 保持「中国 → 美国 → 全球 → 其它」的排序，比单纯按时间更贴近阅读重点
    return picked[:limit], _pick_people(deduped, cfg)


BIZ_KEYWORDS = (
    "美联储", "加息", "降息", "关税", "芯片", "算力", "AI", "财报", "回购",
    "市值", "投资", "收购", "裁员", "上市", "通胀", "政策", "会议", "订单",
    "产能", "股价", "减持", "增持",
)


def _pick_people(pool: List[NewsItem], cfg: Dict[str, Any]) -> List[NewsItem]:
    """从所有新闻里挑出「大佬动态」：人名进标题且带商业语境的优先。"""
    keywords = [k for k in (cfg.get("people_keywords") or []) if k]
    if not keywords:
        return []
    limit = int(cfg.get("people_limit", 3))
    scored: List[tuple] = []
    for item in pool:
        text = f"{item.title}{item.summary}"
        hit = next((k for k in keywords if k in text), None)
        if not hit:
            continue
        if hit in item.title:
            score = 2 if any(word in item.title for word in BIZ_KEYWORDS) else 1
        else:
            score = 0
        if score >= 1:
            scored.append((score, item))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in scored[:limit]]


def _news_eastmoney(source: Dict[str, Any], since: datetime) -> List[NewsItem]:
    payload = http.get_json(
        EM_NEWS_URL.format(column=source.get("column", "344"), trace=str(uuid.uuid4()))
    )
    rows = ((payload or {}).get("data") or {}).get("list") or []
    out: List[NewsItem] = []
    for row in rows:
        title = (row.get("title") or "").strip()
        if not title:
            continue
        raw_time = row.get("showTime") or ""
        if not _in_window(raw_time, since):
            continue
        out.append(
            NewsItem(
                title=title,
                summary=_clean((row.get("summary") or "")),
                url=row.get("uniqueUrl") or row.get("url") or "",
                time=raw_time,
                source=row.get("mediaName") or source.get("name", ""),
            )
        )
    return out


def _news_sina(source: Dict[str, Any], since: datetime) -> List[NewsItem]:
    payload = http.get_json(SINA_NEWS_URL.format(lid=source.get("lid", "2516")))
    rows = ((payload or {}).get("result") or {}).get("data") or []
    out: List[NewsItem] = []
    for row in rows:
        title = (row.get("title") or "").strip()
        if not title:
            continue
        try:
            stamp = int(row.get("ctime") or 0)
        except (TypeError, ValueError):
            stamp = 0
        if stamp:
            dt = datetime.fromtimestamp(stamp, CN_TZ)
            if dt < since:
                continue
            time_text = dt.strftime("%Y-%m-%d %H:%M:%S")
        else:
            time_text = ""
        out.append(
            NewsItem(
                title=title,
                summary=_clean((row.get("intro") or row.get("summary") or "")),
                url=row.get("url") or "",
                time=time_text,
                source=row.get("media_name") or source.get("name", ""),
            )
        )
    return out


def _news_google(source: Dict[str, Any], since: datetime) -> List[NewsItem]:
    """Google 新闻 RSS：国内接口不通时的兜底，全球范围都能拉到。"""
    query = urllib.parse.quote(source.get("query", "央行 OR CPI OR 美联储"))
    text = http.get_text(GOOGLE_NEWS_URL.format(query=query))
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise http.HttpError(f"Google 新闻 RSS 解析失败: {exc}") from exc

    out: List[NewsItem] = []
    for node in root.findall("./channel/item")[:40]:
        title = (node.findtext("title") or "").strip()
        if not title:
            continue
        media = (node.findtext("source") or "").strip() or source.get("name", "")
        if media and title.endswith(f" - {media}"):
            title = title[: -(len(media) + 3)].strip()
        pub_text = (node.findtext("pubDate") or "").strip()
        time_text = ""
        if pub_text:
            try:
                stamp = parsedate_to_datetime(pub_text).astimezone(CN_TZ)
            except (TypeError, ValueError):
                stamp = None
            if stamp is not None:
                if stamp < since:
                    continue
                time_text = stamp.strftime("%Y-%m-%d %H:%M:%S")
        out.append(
            NewsItem(
                title=title,
                summary="",
                url=(node.findtext("link") or "").strip(),
                time=time_text,
                source=media,
            )
        )
    return out


# --------------------------------------------------------------------------- #
# 汇总
# --------------------------------------------------------------------------- #
def collect_all(cfg: Dict[str, Any], previous: Optional[Snapshot] = None) -> Snapshot:
    snap = Snapshot(generated_at=now_cn())

    try:
        snap.quotes = fetch_quotes(cfg)
    except Exception as exc:  # noqa: BLE001
        snap.warnings.append(f"行情获取失败：{exc}")
    if not snap.quotes and previous and previous.quotes:
        snap.quotes = previous.quotes
        snap.warnings.append("行情沿用上次成功数据，请以实际行情为准")

    try:
        snap.china = fetch_china_macro(cfg)
    except Exception as exc:  # noqa: BLE001
        snap.warnings.append(f"国内宏观获取失败：{exc}")
    if not snap.china and previous and previous.china:
        snap.china = previous.china
        snap.warnings.append("国内宏观沿用上次成功数据")

    try:
        snap.us = fetch_us_macro(cfg)
    except Exception as exc:  # noqa: BLE001
        snap.warnings.append(f"海外宏观获取失败：{exc}")
    if not snap.us and previous and previous.us:
        snap.us = previous.us
        snap.warnings.append("海外宏观沿用上次成功数据")

    try:
        snap.sectors = fetch_sectors(cfg)
    except Exception as exc:  # noqa: BLE001
        snap.warnings.append(f"行业板块获取失败：{exc}")
    if not snap.sectors and previous and previous.sectors:
        snap.sectors = previous.sectors
        snap.warnings.append("行业板块沿用上次成功数据")

    try:
        snap.news, snap.people = fetch_news_bundle(cfg)
    except Exception as exc:  # noqa: BLE001
        snap.warnings.append(f"新闻获取失败：{exc}")
    if not snap.news and previous and previous.news:
        snap.news = previous.news
        snap.people = previous.people
        snap.warnings.append("新闻沿用上次成功数据")

    return snap


# --------------------------------------------------------------------------- #
# 小工具
# --------------------------------------------------------------------------- #
def _num(value: Any) -> Optional[float]:
    if value is None or value == "" or value == "-":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _cn_period(raw: str) -> str:
    m = re.search(r"(\d{4})-(\d{2})", raw)
    if m:
        return f"{m.group(1)}年{int(m.group(2))}月"
    m = re.search(r"(\d{4})年(\d{1,2})月", raw)
    if m:
        return f"{m.group(1)}年{int(m.group(2))}月"
    return raw


def _fred_period(date) -> str:
    if date.day == 1:
        return f"{date.year}年{date.month}月"
    return date.strftime("%Y-%m-%d")


def _in_window(raw: str, since: datetime) -> bool:
    if not raw:
        return True
    try:
        dt = datetime.strptime(raw.strip()[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=CN_TZ)
    except ValueError:
        return True
    return dt >= since


def _tag(cfg: Dict[str, Any], text: str) -> str:
    for tag in ("中国", "美国", "全球"):
        for kw in cfg.get("keywords", {}).get(tag, []):
            if kw and kw in text:
                return tag
    return ""
