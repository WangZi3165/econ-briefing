"""配置加载：config.json 覆盖内置默认值，方便不懂代码的人只改一个文件。"""

from __future__ import annotations

import copy
import json
import os
from typing import Any, Dict

DEFAULT_CONFIG: Dict[str, Any] = {
    "title": "每日经济形势简报",
    "timezone": "Asia/Shanghai",
    "max_news": 10,
    "news_window_hours": 30,
    # 行业板块（东方财富行业板块涨跌幅排行）
    "sectors": {"enabled": True, "top": 4, "bottom": 3},
    # 「大佬动态」：命中这些人名的新闻会单独成节
    "people_limit": 3,
    "people_keywords": [
        "黄仁勋", "马斯克", "鲍威尔", "特朗普", "巴菲特", "库克", "奥特曼",
        "雷军", "任正非", "马化腾", "张一鸣", "王传福", "董明珠", "刘强东",
        "马云", "贝森特", "沃什", "孙正义", "梁文锋", "王兴",
    ],
    # ---------------- 行情：东方财富 secid，免 Key ----------------
    "market_groups": [
        {
            "name": "A股与港股",
            "items": [
                {"label": "上证指数", "secid": "1.000001", "sina": "sh000001", "decimals": 2},
                {"label": "深证成指", "secid": "0.399001", "sina": "sz399001", "decimals": 2},
                {"label": "创业板指", "secid": "0.399006", "sina": "sz399006", "decimals": 2},
                {"label": "沪深300", "secid": "1.000300", "sina": "sh000300", "decimals": 2},
                {"label": "恒生指数", "secid": "100.HSI", "sina": "rt_hkHSI", "decimals": 2},
            ],
        },
        {
            "name": "隔夜美股",
            "items": [
                {"label": "标普500", "secid": "100.SPX", "sina": "gb_$inx", "decimals": 2},
                {"label": "道琼斯", "secid": "100.DJIA", "sina": "gb_$dji", "decimals": 2},
                {"label": "纳斯达克", "secid": "100.NDX", "sina": "gb_$ixic", "decimals": 2},
            ],
        },
        {
            "name": "汇率",
            "items": [
                {"label": "美元兑离岸人民币", "secid": "133.USDCNH", "sina": "fx_susdcnh", "decimals": 4},
                {"label": "欧元兑美元", "secid": "119.EURUSD", "sina": "fx_seurusd", "decimals": 4},
                {"label": "美元兑日元", "secid": "119.USDJPY", "sina": "fx_susdjpy", "decimals": 2},
                {"label": "美元指数", "secid": "100.UDI", "sina": "DINIW", "decimals": 2},
            ],
        },
        {
            "name": "大宗商品",
            "items": [
                {"label": "WTI原油", "secid": "102.CL00Y", "sina": "hf_CL", "decimals": 2},
                {"label": "COMEX黄金", "secid": "101.GC00Y", "sina": "hf_GC", "decimals": 1},
                {"label": "COMEX白银", "secid": "101.SI00Y", "sina": "hf_SI", "decimals": 2},
                {
                    "label": "COMEX铜",
                    "secid": "101.HG00Y",
                    "sina": "hf_HG",
                    "sina_scale": 0.01,
                    "decimals": 3,
                },
            ],
        },
    ],
    # ---------------- 国内宏观：东方财富数据中心，免 Key ----------------
    "china_macro": [
        {
            "label": "CPI 同比",
            "report": "RPT_ECONOMY_CPI",
            "field": "NATIONAL_SAME",
            "unit": "%",
            "decimals": 1,
            "change_unit": "pp",
        },
        {
            "label": "PPI 同比",
            "report": "RPT_ECONOMY_PPI",
            "field": "BASE_SAME",
            "unit": "%",
            "decimals": 1,
            "change_unit": "pp",
        },
        {
            "label": "制造业 PMI",
            "report": "RPT_ECONOMY_PMI",
            "field": "MAKE_INDEX",
            "unit": "",
            "decimals": 1,
            "change_unit": "pp",
        },
        {
            "label": "M2 同比",
            "report": "RPT_ECONOMY_CURRENCY_SUPPLY",
            "field": "CURRENCY_SAME",
            "unit": "%",
            "decimals": 1,
            "change_unit": "pp",
        },
    ],
    # ---------------- 海外宏观：FRED，免 Key ----------------
    "us_macro": [
        {
            "label": "美国10年期国债收益率",
            "series": "DGS10",
            "transform": "level",
            "unit": "%",
            "decimals": 2,
            "change_unit": "bp",
            "fallback": "treasury",
            "tenor": "10 Yr",
        },
        {
            "label": "美国CPI 同比",
            "series": "CPIAUCSL",
            "transform": "yoy",
            "unit": "%",
            "decimals": 1,
            "change_unit": "pp",
        },
        {
            "label": "美国失业率",
            "series": "UNRATE",
            "transform": "level",
            "unit": "%",
            "decimals": 1,
            "change_unit": "pp",
        },
        {
            "label": "美国新增非农",
            "series": "PAYEMS",
            "transform": "diff",
            "divisor": 10,
            "unit": "万",
            "decimals": 1,
            "change_unit": "",
        },
        {
            "label": "美联储基准利率",
            "series": "FEDFUNDS",
            "transform": "level",
            "unit": "%",
            "decimals": 2,
            "change_unit": "pp",
        },
    ],
    # ---------------- 新闻源：任意一个活着就能出简报 ----------------
    "news_sources": [
        {"type": "eastmoney", "column": "344", "name": "东方财富"},
        {"type": "sina", "lid": "2516", "name": "新浪财经"},
        {
            "type": "google",
            "query": "央行 OR CPI OR PPI OR 美联储 OR 关税",
            "name": "Google新闻",
        },
    ],
    "keywords": {
        "中国": [
            "央行", "货币政策", "国务院", "发改委", "财政部", "统计局", "工信部",
            "中央经济工作会议", "政治局", "CPI", "PPI", "PMI", "社融", "降准",
            "降息", "LPR", "人民币", "A股", "证监会", "国债", "专项债", "房地产",
        ],
        "美国": [
            "美联储", "鲍威尔", "FOMC", "非农", "美国CPI", "美国通胀", "白宫",
            "特朗普", "关税", "美债", "美元指数", "纳斯达克", "标普",
        ],
        "全球": ["欧洲央行", "日本央行", "OPEC", "原油", "黄金", "IMF", "世贸"],
    },
    # 可选的「今日看点」，会原样出现在简报里，方便你手动备注
    "watch_today": [],
}


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def load(path: str = "config.json") -> Dict[str, Any]:
    """读取 config.json；不存在就只用默认值（开箱即用）。"""
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as fh:
            cfg = _deep_merge(cfg, json.load(fh))
    return cfg
