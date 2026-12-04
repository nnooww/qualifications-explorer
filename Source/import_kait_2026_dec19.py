"""Import four verified December 2026 KAIT examinations with proven scale.

The default command validates archived issuer pages and writes only an audit.
Use ``--import`` to add events to the selected catalog. No later year is inferred.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
AUDIT = ROOT / "audit_kait_2026_dec19.json"
KST = timezone(timedelta(hours=9))
BODY = "사단법인 한국정보통신진흥협회"

SOURCES = {
    "ai": {
        "id": "kait-2026-dec19-ai",
        "url": "https://www.ihd.or.kr/guidecert11.do",
        "path": ROOT / "raw/kait_2026_dec19_ai.html",
        "sha256": "31c0942a0b1b65683a50a429ff32a15b2df347bbf24ce6558f4049f993693063",
    },
    "coding": {
        "id": "kait-2026-dec19-coding",
        "url": "https://www.ihd.or.kr/guidecert8.do",
        "path": ROOT / "raw/kait_2026_dec19_coding.html",
        "sha256": "28bb9603a81f51f8e3fd4fcb3c4340396c014b08fb4e3d5ff8b22e8bb95f98f1",
    },
    "diat": {
        "id": "kait-2026-dec19-diat",
        "url": "https://www.ihd.or.kr/guidecert.do",
        "path": ROOT / "raw/kait_2026_dec19_diat.html",
        "sha256": "164d9c3c252513ec91d01f3d8579997b5a72834d4feef72a1afa715c79eb8d90",
    },
    "search_ads": {
        "id": "kait-2026-dec19-search-ads",
        "url": "https://www.ihd.or.kr/guidecert5.do",
        "path": ROOT / "raw/kait_2026_dec19_search_ads.html",
        "sha256": "5aab437448e62011c267a3ab4ed3111a02b523dd07365e8ff92290578b5b293c",
    },
    "linux": {
        "id": "kait-2026-dec12-linux",
        "url": "https://www.ihd.or.kr/guidecert1.do",
        "path": ROOT / "raw/kait_2026_dec12_linux.html",
        "sha256": "8c9656cd5511464eef035ab71e4026c0a9f29bdb01b663a206f909c1fe930efb",
    },
}

COMMON_REGISTRATION = "11.09.(월) ~ 11.18.(수)"
AI_REGISTRATION = "11.02.(월) ~ 11.13.(금)"
EXAM = "12.19.(토)"
RESULT = "'27.01.08.(금)"
EVENTS = (
    {
        "source": "ai", "row": 6, "anchor": 1, "anchor_cells": ("AI상식", "-"),
        "cells": ("2612회", COMMON_REGISTRATION, EXAM, RESULT),
        "qualification_id": "P:2024-002660", "qualification_name": "AI활용능력/AI상식",
        "grade": "단일등급", "round": "2612회", "registration_start": "2026-11-09",
        "registration_end": "2026-11-18", "code": "ai-common",
    },
    {
        "source": "ai", "row": 8, "anchor": 7,
        "anchor_cells": ("프롬프트 엔지니어 (비대면)", "1급"),
        "cells": ("2602회", AI_REGISTRATION, EXAM, RESULT),
        "qualification_id": "P:2024-003054", "qualification_name": "AI활용능력/프롬프트엔지니어",
        "grade": "1급", "round": "2602회", "registration_start": "2026-11-02",
        "registration_end": "2026-11-13", "code": "ai-prompt-1",
    },
    {
        "source": "ai", "row": 13, "anchor": 13,
        "anchor_cells": ("프로그래밍 (비대면)", "1급"),
        "cells": ("프로그래밍 (비대면)", "1급", "2601회", AI_REGISTRATION, EXAM, RESULT),
        "qualification_id": "P:2024-003053", "qualification_name": "AI활용능력/프로그래밍",
        "grade": "1급", "round": "2601회", "registration_start": "2026-11-02",
        "registration_end": "2026-11-13", "code": "ai-programming-1",
    },
    {
        "source": "ai", "row": 15, "anchor": 15,
        "anchor_cells": ("서비스기획 (비대면)", "전문가"),
        "cells": ("서비스기획 (비대면)", "전문가", "2601회", AI_REGISTRATION, EXAM, RESULT),
        "qualification_id": "P:2024-003052", "qualification_name": "AI활용능력/서비스기획",
        "grade": "전문가", "round": "2601회", "registration_start": "2026-11-02",
        "registration_end": "2026-11-13", "code": "ai-service-expert",
    },
    {
        "source": "coding", "row": 12, "anchor": 7, "anchor_cells": ("2급",),
        "cells": ("2612회", COMMON_REGISTRATION, EXAM, RESULT),
        "qualification_id": "P:2024-001939", "qualification_name": "코딩활용능력",
        "grade": "2급", "round": "2612회", "registration_start": "2026-11-09",
        "registration_end": "2026-11-18", "code": "coding-2",
    },
    {
        "source": "diat", "row": 14, "anchor": 1,
        "anchor_cells": ("디지털정보 활용능력", "초급/중급/고급"),
        "cells": ("2612회", COMMON_REGISTRATION, EXAM, RESULT),
        "qualification_id": "P:2008-0265", "qualification_name": "디지털정보활용능력(DIAT)",
        "grade": "초급/중급/고급", "round": "2612회", "registration_start": "2026-11-09",
        "registration_end": "2026-11-18", "code": "diat-all",
    },
    {
        "source": "search_ads", "row": 4, "anchor": 1,
        "anchor_cells": ("검색광고마케터 (비대면)", "1급"),
        "cells": ("2604회", AI_REGISTRATION, EXAM, RESULT),
        "qualification_id": "P:2012-1136", "qualification_name": "검색광고마케터",
        "grade": "1급", "round": "2604회", "registration_start": "2026-11-02",
        "registration_end": "2026-11-13", "code": "search-ads-1",
    },
    {
        "source": "linux", "row": 12, "anchor": 11,
        "anchor_cells": ("2604회", "1차"),
        "extra_anchor": (5, ("2급",)),
        "cells": ("2차", "10.27.(화) ~ 11.06.(금)", "12.12.(토)", "12.31.(목)"),
        "qualification_id": "P:2008-0268", "qualification_name": "리눅스마스터",
        "grade": "2급", "stage": "2차", "round": "2604회",
        "registration_start": "2026-10-27", "registration_end": "2026-11-06",
        "exam_start": "2026-12-12", "result_date": "2026-12-31",
        "code": "linux-2-second",
    },
)

# The 2025 reported acquisitions for these four credentials alone exceed 1,000.
# The four AI rows are genuine issuer dates, but their published 2024-2025
# acquisitions do not yet establish the user's cumulative threshold.
IMPORT_IDS = frozenset({"P:2024-001939", "P:2008-0265", "P:2012-1136", "P:2008-0268"})
ACCREDITED_IDS = frozenset({"P:2008-0265", "P:2008-0268"})
ACTIVE_SOURCES = tuple(
    source for key, source in SOURCES.items()
    if any(item["source"] == key and item["qualification_id"] in IMPORT_IDS for item in EVENTS)
)
DEFERRED_ACQUISITIONS = {
    "P:2024-002660": {"pqi_id": "115533", "2024": 222, "2025": 382,
                       "raw_path": ROOT / "raw/pqi_kait_2026_dec19_ai_common.html",
                       "sha256": "eb744196d9e8ed7c27043efd118e72d997750eb74641d9abc66dd7114062d237"},
    "P:2024-003054": {"pqi_id": "116476", "2024": 110, "2025": 249,
                       "raw_path": ROOT / "raw/pqi_kait_2026_dec19_ai_prompt.html",
                       "sha256": "efc97d8fd0184c7170ca4d44fc3ef44a33e6e37fc47a1a6eacc6755b00d64ec5"},
    "P:2024-003053": {"pqi_id": "116481", "2025": 11,
                       "raw_path": ROOT / "raw/pqi_kait_2026_dec19_ai_programming.html",
                       "sha256": "6e764b306909cab002b4d29a452dd7dc5ef067a816115a5437da2c54b8fd0dde"},
    "P:2024-003052": {"pqi_id": "116484", "2025": 16,
                       "raw_path": ROOT / "raw/pqi_kait_2026_dec19_ai_service.html",
                       "sha256": "36af1a5494fd49e98ed84ce93733ec6704ab3607b0668c3689b281e1973f4936"},
}


def read_rows() -> dict[str, list[tuple[str, ...]]]:
    parsed = {}
    for key, source in SOURCES.items():
        raw = source["path"].read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest != source["sha256"]:
            raise ValueError(f"KAIT source SHA-256 changed: {key}: {digest}")
        soup = BeautifulSoup(raw.decode("utf-8"), "html.parser")
        tables = soup.find_all("table")
        if not tables:
            raise ValueError(f"KAIT exam table absent: {key}")
        parsed[key] = [
            tuple(cell.get_text(" ", strip=True) for cell in row.find_all(["td", "th"], recursive=False))
            for row in tables[0].find_all("tr")
        ]
    for item in EVENTS:
        rows = parsed[item["source"]]
        if item["row"] >= len(rows) or rows[item["row"]] != item["cells"]:
            raise ValueError(f"KAIT exact exam row changed: {item['code']}")
        if rows[item["anchor"]][:len(item["anchor_cells"])] != item["anchor_cells"]:
            raise ValueError(f"KAIT qualification or grade anchor changed: {item['code']}")
        if "extra_anchor" in item:
            index, expected = item["extra_anchor"]
            if rows[index][:len(expected)] != expected:
                raise ValueError(f"KAIT additional grade anchor changed: {item['code']}")
    return parsed


def verify_deferred_acquisition_sources() -> None:
    for qid, evidence in DEFERRED_ACQUISITIONS.items():
        raw = evidence["raw_path"].read_bytes()
        if hashlib.sha256(raw).hexdigest() != evidence["sha256"]:
            raise ValueError(f"PQI acquisition source SHA-256 changed: {qid}")
        soup = BeautifulSoup(raw.decode("utf-8"), "html.parser")
        if qid.removeprefix("P:") not in soup.get_text(" ", strip=True):
            raise ValueError(f"PQI registration number missing: {qid}")
        tables = [table for table in soup.find_all("table") if "검정연도" in table.get_text(" ", strip=True)]
        if len(tables) != 1:
            raise ValueError(f"PQI acquisition table absent or ambiguous: {qid}")
        totals: dict[str, int] = {}
        for row in tables[0].find_all("tr")[1:]:
            cells = [cell.get_text(" ", strip=True) for cell in row.find_all(["th", "td"], recursive=False)]
            if len(cells) != 7:
                raise ValueError(f"PQI acquisition row changed: {qid}")
            totals[cells[0]] = totals.get(cells[0], 0) + int(cells[5].replace(",", ""))
        expected = {year: count for year, count in evidence.items() if year in ("2024", "2025")}
        if totals != expected:
            raise ValueError(f"PQI acquisition counts changed: {qid}: {totals}")


def build_events() -> list[dict]:
    rows = read_rows()
    verify_deferred_acquisition_sources()
    result = []
    for item in EVENTS:
        if item["qualification_id"] not in IMPORT_IDS:
            continue
        source = SOURCES[item["source"]]
        exam_date = item.get("exam_start", "2026-12-19")
        result_date = item.get("result_date", "2027-01-08")
        stage = item.get("stage")
        payload = {
            "official_row": rows[item["source"]][item["row"]],
            "official_grade_anchor": rows[item["source"]][item["anchor"]],
            "grade": item["grade"],
            "stage": stage,
            "result_year_explicit": result_date.startswith("2027"),
        }
        event = empty_event(
            f"{source['id']}:{item['code']}", source["id"], item["row"],
            item["qualification_name"], payload,
        )
        event.update(
            source_record_id=f"KAIT-2026-{item['round']}-{item['code']}",
            source_record_url=source["url"],
            qualification_id=item["qualification_id"],
            qualification_type="공인민간자격" if item["qualification_id"] in ACCREDITED_IDS else "등록민간자격",
            exam_title=f"2026년 {item['round']} {item['qualification_name']} {item['grade']} {stage or ''} 시험".replace("  ", " "),
            exam_kind="정기검정",
            round_label=f"{item['round']}, {item['grade']}" + (f", {stage}" if stage else ""),
            phase="unspecified",
            phase_raw=stage or "시험",
            schedule_year="2026",
            schedule_year_basis="issuer_2026_exam_schedule",
            registration_start=item["registration_start"],
            registration_end=item["registration_end"],
            online_registration_raw=item["cells"][-3],
            online_registration_start=item["registration_start"],
            online_registration_end=item["registration_end"],
            exam_date_raw=item["cells"][-2],
            exam_start=exam_date,
            exam_end=exam_date,
            result_date=result_date,
        )
        result.append(event)
    return result


def verify_catalog(connection: sqlite3.Connection, events: list[dict]) -> None:
    ids = tuple(source["id"] for source in ACTIVE_SOURCES)
    for event in events:
        identity = connection.execute(
            "SELECT id,name,managing_body,accredited FROM qualification WHERE id=?",
            (event["qualification_id"],),
        ).fetchone()
        expected = (
            event["qualification_id"], event["qualification_name"], BODY,
            "공인" if event["qualification_id"] in ACCREDITED_IDS else "등록",
        )
        if identity != expected:
            raise ValueError(f"KAIT PQI registration identity changed: {identity}, expected {expected}")
        duplicates = connection.execute(
            """SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=?
               AND source_id NOT IN (?, ?, ?, ?)""",
            (event["qualification_id"], event["exam_start"], *ids),
        ).fetchall()
        if duplicates:
            raise ValueError(f"KAIT exam is already present under another source: {duplicates}")


def import_events(connection: sqlite3.Connection, events: list[dict]) -> dict:
    verify_catalog(connection, events)
    ids = tuple(source["id"] for source in ACTIVE_SOURCES)
    before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    old = connection.execute(
        "SELECT COUNT(*) FROM exam_event WHERE source_id IN (?, ?, ?, ?)", ids,
    ).fetchone()[0]
    with connection:
        for source in ACTIVE_SOURCES:
            upsert_source(connection, {
                "id": source["id"],
                "title": "KAIT 2026년 12월 정기검정 일정",
                "provider": "사단법인 한국정보통신진흥협회",
                "source_url": source["url"],
                "raw_path": str(source["path"].relative_to(ROOT)).replace("\\", "/"),
                "retrieved_at_kst": datetime.fromtimestamp(source["path"].stat().st_mtime, KST).isoformat(timespec="seconds"),
                "source_modified_at": None,
                "sha256": source["sha256"],
                "rows": len([event for event in events if event["source_id"] == source["id"]]),
            })
            connection.execute("DELETE FROM exam_event WHERE source_id=?", (source["id"],))
        connection.executemany(INSERT_EVENT, events)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Foreign-key violation after KAIT import")
        after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if after != before - old + len(events):
            raise ValueError("Unexpected KAIT event count change")
    return {"events_before": before, "events_after": after,
            "replaced_source_events": old, "unrelated_events_unchanged": True}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    events = build_events()
    ids = tuple(source["id"] for source in ACTIVE_SOURCES)
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            outcome = import_events(connection, events)
            existing = outcome["replaced_source_events"]
    else:
        with sqlite3.connect(f"file:{args.database}?mode=ro", uri=True) as connection:
            verify_catalog(connection, events)
            existing = connection.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id IN (?, ?, ?, ?)", ids,
            ).fetchone()[0]
        outcome = None
    audit = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "official_sources": [
            {"url": source["url"],
             "raw_path": str(source["path"].relative_to(ROOT)).replace("\\", "/"),
             "sha256": source["sha256"]}
            for source in SOURCES.values()
        ],
        "pqi_registration_ids": [event["qualification_id"] for event in events],
        "acquisition_note": (
            "2025 PQI reported acquisitions prove over 1,000 cumulative for "
            "P:2024-001939 (3,615), P:2008-0265 (74,594), and "
            "P:2012-1136 (1,673), and P:2008-0268 (5,520). "
            "The four AI qualification cumulative totals remain unverified. "
            "Their 2024-2025 reported totals are below 1,000, so their "
            "verified dates are deferred rather than imported."
        ),
        "deferred_ai_candidates": [
            {
                "qualification_id": item["qualification_id"],
                "qualification_name": item["qualification_name"],
                "grade": item["grade"],
                "registration_start": item["registration_start"],
                "registration_end": item["registration_end"],
                "exam_start": "2026-12-19",
                "result_date": "2027-01-08",
                "official_exam_url": SOURCES[item["source"]]["url"],
                "pqi_acquisition_url": "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=" +
                                       DEFERRED_ACQUISITIONS[item["qualification_id"]]["pqi_id"],
                "pqi_raw_path": str(DEFERRED_ACQUISITIONS[item["qualification_id"]]["raw_path"].relative_to(ROOT)).replace("\\", "/"),
                "pqi_sha256": DEFERRED_ACQUISITIONS[item["qualification_id"]]["sha256"],
                "reported_acquisitions_by_year": {
                    year: count for year, count in DEFERRED_ACQUISITIONS[item["qualification_id"]].items()
                    if year in ("2024", "2025")
                },
                "known_2024_2025_total": sum(
                    count for year, count in DEFERRED_ACQUISITIONS[item["qualification_id"]].items()
                    if year in ("2024", "2025")
                ),
                "decision": "defer_cumulative_1000_not_proven",
            }
            for item in EVENTS if item["qualification_id"] not in IMPORT_IDS
        ],
        "events": [
            {"qualification_id": e["qualification_id"], "qualification_type": e["qualification_type"],
             "exam_title": e["exam_title"],
             "registration_start": e["registration_start"],
             "registration_end": e["registration_end"],
             "exam_start": e["exam_start"], "result_date": e["result_date"],
             "official_url": e["source_record_url"]}
            for e in events
        ],
        "database_source_events_before_run": existing,
        "database_writes_this_run": len(events) if args.do_import else 0,
        "imported_this_run": args.do_import,
        "outcome": outcome,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events), "outcome": outcome}, ensure_ascii=False))


if __name__ == "__main__":
    main()
