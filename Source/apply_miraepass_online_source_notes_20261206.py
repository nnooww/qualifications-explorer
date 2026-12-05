"""Validate the canonical Miraepass cards and remove only duplicate extras."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
TARGET = ROOT / "non_qnet_schedule_sources.json"
DUPLICATE_TARGET = ROOT / "private_high_annual_schedule_sources_20261128.json"
SPECS = {
    "P:2022-005386": {
        "name": "병원동행매니저", "issuer": "주식회사 미래사회교육재단",
        "url": "https://www.miraepass.co.kr/info_lect/regular_pro_view.asp?lect_idx=84",
        "raw": "raw/miraepass_2022-005386_20261125.html",
        "sha256": "c0151709dd1b6ad2e27af968214714d6215adb7d619bd7f4bdf93f994649ee4d",
        "label": "미래사회교육재단 병원동행매니저 온라인 시험 안내",
    },
    "P:2024-005509": {
        "name": "통합생활지도사", "issuer": "주식회사 미래사회교육재단",
        "url": "https://www.miraepass.co.kr/info_lect/regular_pro_view.asp?lect_idx=125",
        "raw": "raw/miraepass_2024-005509_20261125.html",
        "sha256": "97e8bedfbe202cbdc6386d0d02060ebac948e70576a0357d83455ba51230c28d",
        "label": "미래사회교육재단 통합생활지도사 온라인 시험 안내",
    },
}


def validated_cards(connection: sqlite3.Connection) -> dict[str, dict]:
    cards = {}
    for qid, spec in SPECS.items():
        raw = (ROOT / spec["raw"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != spec["sha256"]:
            raise ValueError(f"Issuer course raw SHA-256 changed: {qid}")
        text = BeautifulSoup(raw, "html.parser").get_text(" ", strip=True)
        if not all(term in text for term in
                   (spec["name"], qid[2:], "(주)미래사회교육재단",
                    "상시운영", "신청일로부터 60일", "온라인 시험")):
            raise ValueError(f"Issuer course identity or exam mode changed: {qid}")
        identity = connection.execute(
            "SELECT name,family,managing_body,status,registration_number "
            "FROM qualification WHERE id=?", (qid,),
        ).fetchone()
        expected = (spec["name"], "private", spec["issuer"], "등록완료", qid[2:])
        if identity != expected:
            raise ValueError(f"Catalog exact-registration identity changed: {qid}: {identity}")
        dated = connection.execute(
            "SELECT COUNT(*) FROM exam_event WHERE qualification_id=?",
            (qid,),
        ).fetchone()[0]
        if dated:
            raise ValueError(f"Dated exam event exists, review source state first: {qid}")
        cards[qid] = {
            "url": spec["url"], "label": spec["label"],
            "kind": "official_course_online_exam",
            "status_label": "개인별 온라인 시험",
            "note": "발급기관 과정 안내에 등록번호와 (주)미래사회교육재단이 함께 표시됩니다. 신청은 상시 운영하고 신청일부터 60일간 수강하며 온라인 시험을 봅니다. 공통 시험일과 합격 발표일은 공개되지 않았으므로 개인별 응시 시점은 과정에서 확인해 주세요.",
        }
    return cards


def apply_cards(data: dict, duplicate_data: dict, cards: dict[str, dict]) -> bool:
    sources = data["by_qualification"]
    duplicate_sources = duplicate_data["by_qualification"]
    changed = False
    for qid, card in cards.items():
        canonical = sources.get(qid)
        if (canonical is None or canonical.get("url") != card["url"]
                or canonical.get("kind") != "on_demand_exam"
                or canonical.get("status_label") != "개인별 온라인 시험"
                or "60일" not in canonical.get("note", "")):
            raise ValueError(f"Canonical source card requires manual review: {qid}")
        extra = duplicate_sources.get(qid)
        if extra is not None:
            if (extra.get("url") != card["url"]
                    or extra.get("kind") != "official_course_online_exam"):
                raise ValueError(f"Unexpected duplicate source card requires review: {qid}")
            del duplicate_sources[qid]
            changed = True
    return changed


def main() -> None:
    with sqlite3.connect(f"file:{DB}?mode=ro", uri=True) as connection:
        cards = validated_cards(connection)
    data = json.loads(TARGET.read_text(encoding="utf-8"))
    duplicate_data = json.loads(DUPLICATE_TARGET.read_text(encoding="utf-8"))
    changed = apply_cards(data, duplicate_data, cards)
    if changed:
        duplicate_data["updated_at_kst"] = datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds")
        DUPLICATE_TARGET.write_text(json.dumps(duplicate_data, ensure_ascii=False, indent=2) + "\n",
                                    encoding="utf-8")
    print(json.dumps({"changed": changed, "qualification_ids": list(cards)},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
