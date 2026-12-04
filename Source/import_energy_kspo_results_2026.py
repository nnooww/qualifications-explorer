"""Import two official 2026 national-professional exam cycles with December results.

The default invocation verifies archived issuer pages and writes an audit only.
Use ``--import`` to apply the four historical exam stages to a catalog. A past
exam date remains past even when its final result announcement is still ahead.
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
AUDIT = ROOT / "audit_energy_kspo_results_2026.json"
KST = timezone(timedelta(hours=9))
SOURCES = {
    "energy": {
        "id": "energy-architectural-assessor-2026-december-result",
        "url": "https://min24.energy.or.kr/nbea/front/conts/103003000.do",
        "path": ROOT / "raw/national_professional_results_2026_energy.html",
        "sha256": "1d938fbf9350dbcf6e6a424c58d8920c4cfe43ac3a1b4fcb548fe23d30493d30",
        "qualification_id": "NP:건축물에너지평가사",
        "name": "건축물에너지평가사",
        "body": "한국에너지공단",
    },
    "kspo": {
        "id": "kspo-health-exercise-manager-2026-december-result",
        "url": "https://sqms.kspo.or.kr/info/schedPlan.kspo?QF_GRADE_CD=HEXM",
        "path": ROOT / "raw/national_professional_results_2026_kspo.html",
        "sha256": "c18767a695dd6fb1a5765547eacf8706e57b9f97eac5ae412e142f2feedab217",
        "qualification_id": "NP:건강운동관리사",
        "name": "건강운동관리사",
        "body": "서울올림픽기념국민체육진흥공단",
    },
}
ENERGY_ROW = (
    "12회", "4/20(월)∼4/28(화)", "7/11(토)", "7/24(금)",
    "7/24(금)∼8/5(수)", "8/18(화)", "8/18(화)∼8/26(수)",
    "10/24(토)", "12/11(금)",
)
KSPO_ROWS = (
    (
        "구분 일반과정",
        "원서접수 2026.05.07 10:00 (목) ~ 2026.05.11 18:00 (월)",
        "서류접수 2026.05.07 10:00 (목) ~ 2026.05.13 18:00 (수)",
        "수수료납부 2026.05.07 10:00 (목) ~ 2026.05.13 23:30 (수)",
        "시험일 2026.06.13 (토)",
        "합격자발표 2026.06.29 16:00 (월)",
    ),
    (
        "구분 일반과정",
        "원서접수 2026.07.01 10:00 (수) ~ 2026.07.06 18:00 (월)",
        "서류접수 2026.07.01 10:00 (수) ~ 2026.07.07 18:00 (화)",
        "수수료납부 2026.07.01 10:00 (수) ~ 2026.07.07 23:30 (화)",
        "검정일 2026.07.11 (토) ~ 2026.07.12 (일)",
        "합격자발표 2026.07.24 16:00 (금)",
    ),
    ("최종 합격자 발표 2026.12.18 14:00 (금)",),
)


def table_rows(table) -> list[tuple[str, ...]]:
    return [
        tuple(cell.get_text(" ", strip=True) for cell in tr.find_all(["th", "td"], recursive=False))
        for tr in table.find_all("tr")
        if tr.find("td")
    ]


def validate_sources() -> dict[str, object]:
    pages = {}
    for key, source in SOURCES.items():
        raw = source["path"].read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest != source["sha256"]:
            raise ValueError(f"Official {key} page SHA-256 changed: {digest}")
        pages[key] = BeautifulSoup(raw, "html.parser")

    energy = pages["energy"]
    energy_tables = energy.find_all("table")
    if len(energy_tables) != 1 or table_rows(energy_tables[0]) != [ENERGY_ROW]:
        raise ValueError("Energy agency 2026 round 12 schedule table changed")
    if "2026년 건축물에너지평가사 시험시행 일정" not in energy.get_text(" ", strip=True):
        raise ValueError("Energy agency schedule year or qualification changed")

    kspo = pages["kspo"]
    kspo_tables = kspo.find_all("table")
    if len(kspo_tables) != 4:
        raise ValueError("KSPO health exercise manager table count changed")
    if "2026년도 연간일정 계획" not in kspo.get_text(" ", strip=True):
        raise ValueError("KSPO annual schedule year changed")
    if "건강운동관리사" not in kspo.get_text(" ", strip=True):
        raise ValueError("KSPO selected qualification changed")
    for index, expected in ((0, KSPO_ROWS[0]), (1, KSPO_ROWS[1]), (3, KSPO_ROWS[2])):
        if table_rows(kspo_tables[index]) != [expected]:
            raise ValueError(f"KSPO schedule table {index} changed")
    return {
        "energy_round": ENERGY_ROW,
        "kspo_written": KSPO_ROWS[0],
        "kspo_practical_or_oral": KSPO_ROWS[1],
        "kspo_final_result": KSPO_ROWS[2],
    }


def build_events() -> list[dict]:
    validated_rows = validate_sources()
    specifications = (
        (
            "energy", "written", "제12회 제1차 필기시험", "제12회",
            "2026-04-20", "2026-04-28", "2026-07-11", "2026-07-11",
            "2026-08-18", None, {"preliminary_result_date": "2026-07-24", "official_row": validated_rows["energy_round"]},
        ),
        (
            "energy", "practical", "제12회 제2차 시험", "제12회",
            "2026-08-18", "2026-08-26", "2026-10-24", "2026-10-24",
            "2026-12-11", "10:00", {"official_row": validated_rows["energy_round"]},
        ),
        (
            "kspo", "written", "2026년 일반과정 필기시험", "2026년 일반과정",
            "2026-05-07", "2026-05-11", "2026-06-13", "2026-06-13",
            "2026-06-29", "16:00", {"official_row": validated_rows["kspo_written"]},
        ),
        (
            "kspo", "practical_or_oral", "2026년 일반과정 실기·구술시험 및 최종 합격 발표", "2026년 일반과정",
            "2026-07-01", "2026-07-06", "2026-07-11", "2026-07-12",
            "2026-12-18", "14:00", {
                "practical_or_oral_result_date": "2026-07-24",
                "practical_or_oral_result_time": "16:00",
                "final_result_after_training": True,
                "official_exam_row": validated_rows["kspo_practical_or_oral"],
                "official_final_result_row": validated_rows["kspo_final_result"],
            },
        ),
    )
    events = []
    for source_row, (key, phase, title, round_label, reg_start, reg_end,
                     exam_start, exam_end, result_date, result_time, raw) in enumerate(specifications, 1):
        source = SOURCES[key]
        raw = {**raw, "result_time": result_time, "official_source_url": source["url"]}
        event = empty_event(
            f"{source['id']}:{phase}", source["id"], source_row, source["name"], raw,
        )
        event.update(
            source_record_id="2026-round-12" if key == "energy" else "HEXM-2026",
            source_record_url=source["url"],
            qualification_id=source["qualification_id"],
            qualification_type="국가전문자격",
            exam_title=f"{source['name']} {title}",
            exam_kind="자격검정",
            round_label=round_label,
            phase=phase,
            phase_raw="필기" if phase == "written" else "실기·구술" if phase == "practical_or_oral" else "제2차",
            schedule_year="2026",
            schedule_year_basis="official_issuer_schedule",
            registration_start=reg_start,
            registration_end=reg_end,
            online_registration_raw=f"{reg_start} ~ {reg_end}",
            online_registration_start=reg_start,
            online_registration_end=reg_end,
            exam_date_raw=exam_start if exam_end == exam_start else f"{exam_start} ~ {exam_end}",
            exam_start=exam_start,
            exam_end=exam_end,
            result_date=result_date,
        )
        events.append(event)
    return events


def verify_catalog(connection: sqlite3.Connection, events: list[dict]) -> None:
    for source in SOURCES.values():
        identity = connection.execute(
            "SELECT family,name,managing_body FROM qualification WHERE id=?",
            (source["qualification_id"],),
        ).fetchone()
        expected = ("national_professional", source["name"], source["body"])
        if identity != expected:
            raise ValueError(f"Qualification identity changed: {source['qualification_id']}: {identity}")
    for event in events:
        duplicate = connection.execute(
            """SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=?
               AND phase=? AND source_id<>?""",
            (event["qualification_id"], event["exam_start"], event["phase"], event["source_id"]),
        ).fetchone()
        if duplicate:
            raise ValueError(f"Exam already recorded by another source: {duplicate[0]}")


def import_events(connection: sqlite3.Connection, events: list[dict]) -> dict:
    verify_catalog(connection, events)
    total_before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    old_count = connection.execute(
        "SELECT COUNT(*) FROM exam_event WHERE source_id IN (?, ?)",
        tuple(source["id"] for source in SOURCES.values()),
    ).fetchone()[0]
    with connection:
        for source in SOURCES.values():
            upsert_source(connection, {
                "id": source["id"],
                "title": f"{source['name']} 2026년 공식 자격시험 일정",
                "provider": source["body"],
                "source_url": source["url"],
                "raw_path": str(source["path"].relative_to(ROOT)).replace("\\", "/"),
                "retrieved_at_kst": datetime.fromtimestamp(source["path"].stat().st_mtime, KST).isoformat(timespec="seconds"),
                "source_modified_at": None,
                "sha256": source["sha256"],
                "rows": sum(event["source_id"] == source["id"] for event in events),
            })
            connection.execute("DELETE FROM exam_event WHERE source_id=?", (source["id"],))
        connection.executemany(INSERT_EVENT, events)
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise ValueError(f"Foreign-key violation: {violations[:3]}")
        total_after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if total_after != total_before - old_count + len(events):
            raise ValueError("Unexpected exam event count change")
    return {
        "events_before": total_before,
        "events_after": total_after,
        "replaced_source_events": old_count,
        "unrelated_events_unchanged": True,
    }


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
            existing = connection.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id IN (?, ?)",
                tuple(source["id"] for source in SOURCES.values()),
            ).fetchone()[0]
        outcome = None
    audit = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "sources": [
            {
                "qualification_id": source["qualification_id"],
                "official_url": source["url"],
                "raw_path": str(source["path"].relative_to(ROOT)).replace("\\", "/"),
                "sha256": source["sha256"],
            }
            for source in SOURCES.values()
        ],
        "events": [
            {
                "qualification_id": event["qualification_id"],
                "phase": event["phase"],
                "registration_start": event["registration_start"],
                "registration_end": event["registration_end"],
                "exam_start": event["exam_start"],
                "exam_end": event["exam_end"],
                "result_date": event["result_date"],
                "result_time": json.loads(event["raw_payload_json"])["result_time"],
            }
            for event in events
        ],
        "kspo_practical_result_date": "2026-07-24",
        "kspo_final_result_is_after_training": True,
        "database_writes_this_run": len(events) if args.do_import else 0,
        "database_source_events_before_run": outcome["replaced_source_events"] if outcome else existing,
        "imported_this_run": args.do_import,
        "outcome": outcome,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events), "outcome": outcome}, ensure_ascii=False))


if __name__ == "__main__":
    main()
