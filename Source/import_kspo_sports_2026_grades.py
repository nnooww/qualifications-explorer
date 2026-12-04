"""Import verified 2026 exam stages for two 1급 스포츠지도사 grades.

Both grades have a separate final qualification announcement on 2026-12-18.
That milestone follows training and is recorded in the audit and raw payload,
not misrepresented as the result of an earlier written/practical exam.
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

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
AUDIT = ROOT / "audit_kspo_sports_2026_grades.json"
KST = timezone(timedelta(hours=9))
QID = "NP:스포츠지도사"
NAME = "스포츠지도사"
BODY = "서울올림픽기념국민체육진흥공단"
FINAL_RESULT = "2026-12-18"
SOURCES = {
    "PSC1": {
        "grade": "1급 전문스포츠지도사",
        "source_id": "kspo-sports-2026-psc1",
        "url": "https://sqms.kspo.or.kr/info/schedPlan.kspo?QF_GRADE_CD=PSC1",
        "raw": "raw/kspo_sports_psc1_2026_20261205.html",
        "sha256": "9086048edab7809a10a0a1999d3aee7c51573dd02a1e6bee092a4fba7d108872",
    },
    "DSC1": {
        "grade": "1급 장애인스포츠지도사",
        "source_id": "kspo-sports-2026-dsc1",
        "url": "https://sqms.kspo.or.kr/info/schedPlan.kspo?QF_GRADE_CD=DSC1",
        "raw": "raw/kspo_sports_dsc1_2026_20261205.html",
        "sha256": "8d17887e7a48ab3c03d50336f52d146d1ae2e14f6c2bca7e329de7916660ed7c",
    },
}

STAGES = [
    {"grade": "PSC1", "key": "written", "phase": "written", "phase_raw": "필기시험",
     "title": "2026년 1급 전문스포츠지도사 필기시험", "registration_start": "2026-03-12",
     "registration_end": "2026-03-16", "exam_start": "2026-04-18", "exam_end": "2026-04-18",
     "result_date": "2026-05-08", "official_exam": "2026.04.18 (토)",
     "official_result": "2026.05.08 16:00 (금)"},
    {"grade": "DSC1", "key": "written", "phase": "written", "phase_raw": "필기시험",
     "title": "2026년 1급 장애인스포츠지도사 필기시험", "registration_start": "2026-03-12",
     "registration_end": "2026-03-16", "exam_start": "2026-04-18", "exam_end": "2026-04-18",
     "result_date": "2026-05-08", "official_exam": "2026.04.18 (토)",
     "official_result": "2026.05.08 16:00 (금)"},
    {"grade": "DSC1", "key": "winter_practical", "phase": "practical_or_oral",
     "phase_raw": "실기·구술시험(동계 설상)",
     "title": "2026년 1급 장애인스포츠지도사 동계 실기·구술시험",
     "registration_start": "2026-01-26", "registration_end": "2026-01-29",
     "exam_start": "2026-02-02", "exam_end": "2026-03-01", "result_date": "2026-03-06",
     "official_exam": "2026.02.02 (월) ~ 2026.03.01 (일)",
     "official_result": "2026.03.06 16:00 (금)"},
    {"grade": "DSC1", "key": "summer_practical", "phase": "practical_or_oral",
     "phase_raw": "실기·구술시험(하계·동계 빙상)",
     "title": "2026년 1급 장애인스포츠지도사 하계·빙상 실기·구술시험",
     "registration_start": "2026-05-18", "registration_end": "2026-05-21",
     "exam_start": "2026-05-26", "exam_end": "2026-07-10", "result_date": "2026-07-15",
     "official_exam": "2026.05.26 (화) ~ 2026.07.10 (금)",
     "official_result": "2026.07.15 16:00 (수)"},
]


def validate_sources() -> dict[str, str]:
    texts = {}
    for code, source in SOURCES.items():
        raw = (ROOT / source["raw"]).read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest != source["sha256"]:
            raise ValueError(f"KSPO official archive SHA-256 changed for {code}: {digest}")
        text = re.sub(r"\s+", " ", BeautifulSoup(raw, "html.parser").get_text(" ", strip=True))
        if f"2026년도 연간일정 계획 {source['grade']}" not in text:
            raise ValueError(f"Wrong KSPO grade page: {code}")
        if "최종 합격자 발표 2026.12.18 14:00 (금)" not in text:
            raise ValueError(f"KSPO final qualification result changed: {code}")
        if "2026.08.01 (토) ~ 2026.12.05 (토)" not in text:
            raise ValueError(f"KSPO training window changed: {code}")
        texts[code] = text
    for stage in STAGES:
        text = texts[stage["grade"]]
        for field in ("official_exam", "official_result"):
            if stage[field] not in text:
                raise ValueError(f"KSPO {stage['grade']} {stage['key']} {field} changed")
    return texts


def build_events() -> list[dict]:
    validate_sources()
    events = []
    for index, stage in enumerate(STAGES, 1):
        source = SOURCES[stage["grade"]]
        event = empty_event(
            f"{source['source_id']}:{stage['key']}", source["source_id"], index, NAME,
            {"grade": source["grade"], "stage_result_date": stage["result_date"],
             "final_qualification_result_date": FINAL_RESULT,
             "final_result_follows_training": True,
             "official_page_sha256": source["sha256"]},
        )
        event.update(
            source_record_id=f"KSPO-2026-{stage['grade']}-{stage['key']}",
            source_record_url=source["url"],
            qualification_id=QID,
            qualification_type="국가전문자격",
            exam_title=stage["title"],
            exam_kind="자격검정",
            round_label=f"2026년 {source['grade']}",
            phase=stage["phase"],
            phase_raw=stage["phase_raw"],
            schedule_year="2026",
            schedule_year_basis="official_kspo_grade_calendar",
            registration_start=stage["registration_start"],
            registration_end=stage["registration_end"],
            online_registration_start=stage["registration_start"],
            online_registration_end=stage["registration_end"],
            exam_date_raw=stage["official_exam"],
            exam_start=stage["exam_start"],
            exam_end=stage["exam_end"],
            result_date=stage["result_date"],
        )
        events.append(event)
    return events


def verify_catalog(connection: sqlite3.Connection, events: list[dict]) -> None:
    identity = connection.execute(
        "SELECT family,name,managing_body FROM qualification WHERE id=?", (QID,),
    ).fetchone()
    if identity != ("national_professional", NAME, BODY):
        raise ValueError(f"KSPO qualification identity changed: {identity}")
    for event in events:
        duplicates = connection.execute(
            """SELECT id,exam_title FROM exam_event WHERE qualification_id=?
               AND exam_start=? AND exam_end=? AND phase=? AND source_id<>?""",
            (QID, event["exam_start"], event["exam_end"], event["phase"], event["source_id"]),
        ).fetchall()
        grade = event["round_label"].removeprefix("2026년 ")
        if any(grade in (other_title or "") for _, other_title in duplicates):
            raise ValueError(f"KSPO stage already recorded by another source: {duplicates}")


def import_events(connection: sqlite3.Connection, events: list[dict]) -> dict:
    verify_catalog(connection, events)
    source_ids = tuple(source["source_id"] for source in SOURCES.values())
    before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    old = connection.execute(
        f"SELECT COUNT(*) FROM exam_event WHERE source_id IN ({','.join('?' for _ in source_ids)})",
        source_ids,
    ).fetchone()[0]
    with connection:
        for source in SOURCES.values():
            raw_path = ROOT / source["raw"]
            upsert_source(connection, {
                "id": source["source_id"],
                "title": f"2026년도 {source['grade']} 연간일정 계획",
                "provider": BODY,
                "source_url": source["url"],
                "raw_path": source["raw"],
                "retrieved_at_kst": datetime.fromtimestamp(raw_path.stat().st_mtime, KST).isoformat(timespec="seconds"),
                "source_modified_at": None,
                "sha256": source["sha256"],
                "rows": sum(e["source_id"] == source["source_id"] for e in events),
            })
            connection.execute("DELETE FROM exam_event WHERE source_id=?", (source["source_id"],))
        connection.executemany(INSERT_EVENT, events)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Foreign-key violation after KSPO sports import")
        after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if after != before - old + len(events):
            raise ValueError("Unexpected KSPO sports event count")
    return {"events_before": before, "events_after": after, "replaced_source_events": old}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    events = build_events()
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            outcome = import_events(connection, events)
    else:
        with sqlite3.connect(f"file:{args.database}?mode=ro", uri=True) as connection:
            verify_catalog(connection, events)
        outcome = None
    audit = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "qualification_id": QID,
        "official_sources": SOURCES,
        "exam_stages": [{key: event[key] for key in (
            "id", "exam_title", "registration_start", "registration_end",
            "exam_start", "exam_end", "result_date", "source_record_url",
        )} for event in events],
        "future_final_result_date": FINAL_RESULT,
        "final_result_time": "14:00",
        "final_result_after_training": True,
        "training_window": ["2026-08-01", "2026-12-05"],
        "final_result_not_a_stage_exam_result": True,
        "future_exam_date_found": False,
        "import_applied": args.do_import,
        "import_outcome": outcome,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"events": len(events), "import_applied": args.do_import, "outcome": outcome}, ensure_ascii=False))


if __name__ == "__main__":
    main()
