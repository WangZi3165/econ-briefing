"""快照的本地存档：用于「上次成功数据」兜底。"""

from __future__ import annotations

import json
import os
from dataclasses import asdict
from datetime import datetime
from typing import Any, Dict, Optional

from .model import Indicator, NewsItem, Quote, Sector, Snapshot


def snapshot_to_dict(snap: Snapshot) -> Dict[str, Any]:
    return {
        "generated_at": snap.generated_at.isoformat(),
        "quotes": [asdict(q) for q in snap.quotes],
        "sectors": [asdict(s) for s in snap.sectors],
        "china": [asdict(i) for i in snap.china],
        "us": [asdict(i) for i in snap.us],
        "news": [asdict(n) for n in snap.news],
        "people": [asdict(n) for n in snap.people],
        "warnings": list(snap.warnings),
    }


def snapshot_from_dict(data: Dict[str, Any]) -> Snapshot:
    return Snapshot(
        generated_at=datetime.fromisoformat(data["generated_at"]),
        quotes=[Quote(**q) for q in data.get("quotes", [])],
        sectors=[Sector(**s) for s in data.get("sectors", [])],
        china=[Indicator(**i) for i in data.get("china", [])],
        us=[Indicator(**i) for i in data.get("us", [])],
        news=[NewsItem(**n) for n in data.get("news", [])],
        people=[NewsItem(**n) for n in data.get("people", [])],
        warnings=list(data.get("warnings", [])),
    )


def save(snap: Snapshot, path: str) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(snapshot_to_dict(snap), fh, ensure_ascii=False, indent=2)


def load(path: str) -> Optional[Snapshot]:
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return snapshot_from_dict(json.load(fh))
    except Exception:  # noqa: BLE001 - 存档损坏不应阻断主流程
        return None
