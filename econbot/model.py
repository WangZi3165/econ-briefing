"""数据结构定义。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional


@dataclass
class Quote:
    """一条行情。value 已按小数位还原，change_pct 为百分比数值（-0.65 表示 -0.65%）。"""

    group: str
    label: str
    value: float
    change_pct: Optional[float] = None
    decimals: int = 2

    @property
    def up(self) -> bool:
        return (self.change_pct or 0) > 0

    @property
    def down(self) -> bool:
        return (self.change_pct or 0) < 0

    def fmt_value(self) -> str:
        return f"{self.value:,.{self.decimals}f}"

    def fmt_change(self) -> str:
        if self.change_pct is None:
            return "—"
        return f"{self.change_pct:+.2f}%"


@dataclass
class Indicator:
    """宏观指标。

    change_unit 说明 change 的含义：
      ""     —— 与上期相比的绝对变化（单位同 unit）
      "pct"  —— 同比/环比，本身就是百分比
      "bp"   —— 基点变化（利率类）
    """

    label: str
    value: float
    unit: str = ""
    period: str = ""
    prev_value: Optional[float] = None
    source: str = ""
    decimals: int = 2
    change_unit: str = ""

    def fmt_value(self) -> str:
        return f"{self.value:,.{self.decimals}f}{self.unit}"

    def change(self) -> Optional[float]:
        if self.prev_value is None:
            return None
        return self.value - self.prev_value


@dataclass
class Sector:
    """行业板块表现。net_inflow_yi 为主力净流入，单位亿元。"""

    name: str
    change_pct: float
    net_inflow_yi: Optional[float] = None
    kind: str = "领涨"

    def fmt_change(self) -> str:
        return f"{self.change_pct:+.2f}%"

    def fmt_inflow(self) -> str:
        if self.net_inflow_yi is None:
            return ""
        return f"{self.net_inflow_yi:+.1f}亿"


@dataclass
class NewsItem:
    title: str
    summary: str = ""
    url: str = ""
    time: str = ""
    source: str = ""
    tag: str = ""


@dataclass
class Snapshot:
    """一次采集的完整数据。"""

    generated_at: datetime
    quotes: List[Quote] = field(default_factory=list)
    sectors: List["Sector"] = field(default_factory=list)
    china: List[Indicator] = field(default_factory=list)
    us: List[Indicator] = field(default_factory=list)
    news: List[NewsItem] = field(default_factory=list)
    people: List[NewsItem] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    demo: bool = False

    def groups(self):
        """按原始顺序返回 [(group_name, [Quote, ...]), ...]。"""
        order: List[str] = []
        bucket = {}
        for q in self.quotes:
            if q.group not in bucket:
                bucket[q.group] = []
                order.append(q.group)
            bucket[q.group].append(q)
        return [(g, bucket[g]) for g in order]

    def get_quote(self, label_part: str) -> Optional[Quote]:
        for q in self.quotes:
            if label_part in q.label or label_part in q.group:
                return q
        return None


@dataclass
class Briefing:
    """最终要推送的简报内容。"""

    headline: str
    key_points: List[str]
    market_read: str
    watch_today: List[str]
    conclusion: str = ""
    generated_by: str = "rules"  # rules / llm
