"""Apply the official cumulative 634-person total for 반려동물행동지도사.

The 2026 final qualification decision is scheduled for late December, so the
May 2026 ministry total remains the latest completed-cohort total as of
2026-11-25. Recheck this verdict after the 2026 final results are published.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from build_exam_events import upsert_source


ROOT = Path(__file__).resolve().parent
MINISTRY_HTML = ROOT / "raw" / "mafra_pet_behavior_cumulative_20261125.html"
SCHEDULE_HTML = ROOT / "raw" / "apms_pet_exam_schedule_20261125.html"
AUDIT = ROOT / "audit_pet_behavior_cumulative_2026.json"
SOURCE_ID = "mafra-pet-behavior-cumulative-2026"
SCHEDULE_SOURCE_ID = "apms-pet-behavior-schedule-20261125"
OFFICIAL_URL = (
    "https://mafra.go.kr/home/5109/subview.do?enc="
    "Zm5jdDF8QEB8JTJGYmJzJTJGaG9tZSUyRjc5MiUyRjU3ODA0MyUyRmFydGNsVmlldy5kbyUzRg%3D%3D"
)
SCHEDULE_URL = "https://apms.epis.or.kr/pet/home/kor/M114193664/contents.do"
MINISTRY_SHA256 = "929368d89c0d55ab0d2bb84ee2513516820b8013e4373b9ad500f4e50da8c606"
SCHEDULE_SHA256 = "bc6b56c61e07a8b5ceaaf5bdf574e519ce01e2428abf3b9a520391cbfde26b7d"
QUALIFICATION_ID = "NP:반려동물행동지도사"


def verified_evidence() -> dict:
    ministry_raw = MINISTRY_HTML.read_bytes()
    schedule_raw = SCHEDULE_HTML.read_bytes()
    if hashlib.sha256(ministry_raw).hexdigest() != MINISTRY_SHA256:
        raise ValueError("Ministry announcement hash mismatch")
    if hashlib.sha256(schedule_raw).hexdigest() != SCHEDULE_SHA256:
        raise ValueError("2026 exam schedule hash mismatch")
    ministry_text = BeautifulSoup(ministry_raw, "html.parser").get_text(" ", strip=True)
    schedule_text = BeautifulSoup(schedule_raw, "html.parser").get_text(" ", strip=True)
    if "제3회 반려동물행동지도사" not in ministry_text:
        raise ValueError("Wrong ministry announcement")
    count_match = re.search(
        r"현재까지\s*총\s*(\d+)\s*명\s*\(\s*1\s*급\s*(\d+)\s*명\s*,\s*"
        r"2\s*급\s*(\d+)\s*명\s*\)\s*의\s*합격자", ministry_text,
    )
    if not count_match:
        raise ValueError("Official cumulative total not found")
    total, first, second = map(int, count_match.groups())
    if (total, first, second) != (634, 4, 630) or first + second != total:
        raise ValueError("Unexpected official cumulative total")
    if "2026년도 제3회 반려동물행동지도사" not in schedule_text or "12월 말 예정" not in schedule_text:
        raise ValueError("2026 final result timing not verified")
    return {"total": total, "grade_1": first, "grade_2": second,
            "ministry_announced_on": "2026-05-29", "final_2026_result": "2026-12-late-planned"}


def check_identity(connection: sqlite3.Connection) -> None:
    row = connection.execute(
        "SELECT id,name,family FROM qualification WHERE id=?", (QUALIFICATION_ID,)
    ).fetchone()
    if row != (QUALIFICATION_ID, "반려동물행동지도사", "national_professional"):
        raise ValueError(f"Qualification identity mismatch: {row}")


def apply(connection: sqlite3.Connection, evidence: dict) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    retrieved_at = datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds")
    with connection:
        for identifier, title, provider, url, path, sha in (
            (SOURCE_ID, "제3회 반려동물행동지도사 자격시험 시행 보도자료",
             "농림축산식품부", OFFICIAL_URL, MINISTRY_HTML, MINISTRY_SHA256),
            (SCHEDULE_SOURCE_ID, "2026년 반려동물행동지도사 자격시험 연간 일정",
             "농림수산식품교육문화정보원", SCHEDULE_URL, SCHEDULE_HTML, SCHEDULE_SHA256),
        ):
            upsert_source(connection, {
                "id": identifier, "title": title, "provider": provider,
                "source_url": url, "raw_path": path.relative_to(ROOT).as_posix(),
                "retrieved_at_kst": retrieved_at, "source_modified_at": None,
                "sha256": sha, "rows": 1,
            })
        connection.execute(
            """INSERT INTO qualification_acquisition_evidence
            (qualification_id, lower_bound_count, period_end_year, source_id,
             source_url, source_sha256, verdict, breakdown_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(qualification_id) DO UPDATE SET
                lower_bound_count=excluded.lower_bound_count,
                period_end_year=excluded.period_end_year,
                source_id=excluded.source_id,
                source_url=excluded.source_url,
                source_sha256=excluded.source_sha256,
                verdict=excluded.verdict,
                breakdown_json=excluded.breakdown_json""",
            (QUALIFICATION_ID, evidence["total"], 2026, SOURCE_ID, OFFICIAL_URL,
             MINISTRY_SHA256, "at_or_below_1000_verified",
             json.dumps({**evidence, "schedule_source_url": SCHEDULE_URL,
                         "schedule_sha256": SCHEDULE_SHA256}, ensure_ascii=False)),
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    evidence = verified_evidence()
    with sqlite3.connect(args.database, timeout=30) as connection:
        check_identity(connection)
        if args.apply:
            apply(connection, evidence)
    audit = {"qualification_id": QUALIFICATION_ID, **evidence,
             "source_url": OFFICIAL_URL, "source_sha256": MINISTRY_SHA256,
             "schedule_source_url": SCHEDULE_URL, "schedule_sha256": SCHEDULE_SHA256,
             "verdict": "at_or_below_1000_verified",
             "caveat": "Recheck when 2026 final qualifiers are published in late December.",
             "applied": args.apply}
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(audit, ensure_ascii=False))


if __name__ == "__main__":
    main()
