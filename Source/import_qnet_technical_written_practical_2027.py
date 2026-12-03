"""Import exact 2027 third-round written practical dates from Q-Net's plan.

These are the 필답형 component days for the 120 explicitly named subjects.
The broader practical-exam windows remain separate: a subject may also have a
작업형 component on another day, and the notice says this list can be adjusted.
Application dates come from the matching third-round MOEL annual plan, not
from the subject-specific Q-Net component table.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import fitz

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
PDF = ROOT / "raw/qnet_technical_2027_plan_20261128.pdf"
AUDIT = ROOT / "audit_qnet_technical_written_practical_2027.json"
SHA256 = "34c596c964633c0db10675e349e6db6b6907d104ef7f9ea4cc6229531bd81b74"
NOTICE = "https://www.q-net.or.kr/man004.do?ARTL_SEQ=5283125&BOARD_ID=Q001&gSite=Q&id=man00402"
SOURCE_ID = "qnet-2027-third-written-practical"
RESULT_DATE = "2027-12-31"
ROW = re.compile(r"(?m)^(\d+)\n(기사|산업기사|서비스)\n([12]부\(\d\d:\d\d\))\n([^\n]+)")
PAGE_DAYS = ((18, "2027-11-06"), (19, "2027-11-06"),
             (20, "2027-11-14"), (21, "2027-11-14"))
OLD_NAME = {"산림종묘기사(구. 임업종묘기사)": "임업종묘기사"}


def source_rows() -> list[dict]:
    data = PDF.read_bytes()
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError("Reviewed Q-Net technical PDF changed")
    rows = []
    with fitz.open(PDF) as document:
        if len(document) != 24:
            raise ValueError("Q-Net 2027 technical plan page count changed")
        cover = document[0].get_text()
        if "공고제2026-195호" not in cover or "2026년11월27일" not in cover:
            raise ValueError("Q-Net 2027 technical plan identity changed")
        grading = document[1].get_text()
        if ("현지채점종목: 1차 합격자 발표일" not in grading
                or "중앙채점(복합형종목 포함)종목: 2차 합격자 발표일" not in grading):
            raise ValueError("Q-Net practical result-date grading rule changed")
        schedule = document[5].get_text().split("3) 기사(산업기사·서비스분야)", 1)
        if len(schedule) != 2 or "제3회" not in schedule[1]:
            raise ValueError("Q-Net third-round practical plan missing")
        third_round = schedule[1].split("제3회", 1)[1]
        if ("1차12. 24.(금)" not in third_round
                or "2차12. 31.(금)" not in third_round):
            raise ValueError("Q-Net third-round two-stage results changed")
        if "2027년 정기 기사 제3회 필답형 실기시험 일정" not in document[18].get_text():
            raise ValueError("Q-Net subject list is no longer labeled written practical")
        caution = document[21].get_text()
        if "일부 조정될 수 있으며" not in caution or "당일복합형 종목은 포함되지 않음" not in caution:
            raise ValueError("Q-Net written-practical list caveat changed")
        for page, day in PAGE_DAYS:
            text = document[page].get_text()
            if page == 18 and "11. 6.(토) 시행 종목" not in text:
                raise ValueError("Q-Net 11/6 technical table changed")
            if page == 20 and "11. 14.(일) 시행 종목" not in text:
                raise ValueError("Q-Net 11/14 technical table changed")
            for match in ROW.finditer(text):
                name = match.group(4).strip()
                part = match.group(3)
                rows.append({
                    "page": page + 1,
                    "day": day,
                    "ordinal": int(match.group(1)),
                    "grade": match.group(2),
                    "part": part,
                    "name_raw": name,
                    "name_current": OLD_NAME.get(name, name),
                    "start_time": part[part.index("(") + 1:part.index(")")],
                })
    by_day = {day: [row for row in rows if row["day"] == day]
              for day in {row["day"] for row in rows}}
    if (len(rows) != 120 or len(by_day["2027-11-06"]) != 57
            or len(by_day["2027-11-14"]) != 63):
        raise ValueError("Q-Net third-round subject counts changed")
    for day, group in by_day.items():
        expected_ordinals = list(range(1, 58 if day == "2027-11-06" else 64))
        if [row["ordinal"] for row in group] != expected_ordinals:
            raise ValueError(f"Q-Net third-round row order changed: {day}")
    return rows


def build_events(connection: sqlite3.Connection) -> list[dict]:
    result = []
    for source_row, item in enumerate(source_rows(), 1):
        matches = connection.execute(
            "SELECT id,name,status FROM qualification "
            "WHERE family='national_technical' AND name=?",
            (item["name_current"],),
        ).fetchall()
        if len(matches) != 1 or matches[0][2] is not None:
            raise ValueError(f"Q-Net technical subject identity mismatch: {item}: {matches}")
        identifier, current_name, _ = matches[0]
        if item["grade"] == "기사" and not identifier.startswith("NT:기사:"):
            raise ValueError(f"기사 grade mismatch: {item}: {identifier}")
        if item["grade"] == "산업기사" and not identifier.startswith("NT:산업기사:"):
            raise ValueError(f"산업기사 grade mismatch: {item}: {identifier}")
        if item["grade"] == "서비스" and not identifier.startswith(("QN:T:", "NT:전문사무:")):
            raise ValueError(f"서비스 grade mismatch: {item}: {identifier}")
        broad_matches = connection.execute(
            "SELECT id,source_id,exam_start,exam_end,registration_start,registration_end,"
            "result_date,result_date_end "
            "FROM exam_event WHERE qualification_id=? "
            "AND source_id='moel-2027-other-grades-plan' "
            "AND schedule_year='2027' AND phase='practical' "
            "AND round_label LIKE '%3회%' AND exam_start<=? AND exam_end>=?",
            (identifier, item["day"], item["day"]),
        ).fetchall()
        if len(broad_matches) != 1:
            raise ValueError(f"Q-Net sitting needs one matching MOEL third-round plan: {item}")
        broad = broad_matches[0]
        if not broad[4] or not broad[5] or broad[4] > broad[5]:
            raise ValueError(f"MOEL third-round registration is missing or reversed: {item}")
        if (broad[6], broad[7]) != ("2027-12-24", RESULT_DATE):
            raise ValueError(f"MOEL third-round result dates conflict with Q-Net: {item}")
        conflicting = connection.execute(
            "SELECT id,source_id,exam_start,result_date FROM exam_event "
            "WHERE qualification_id=? AND schedule_year='2027' AND phase='practical' "
            "AND round_label LIKE '%3회%' "
            "AND source_id NOT IN (?, ?) AND id<>?",
            (identifier, broad[1], SOURCE_ID, f"{SOURCE_ID}:{identifier}"),
        ).fetchall()
        if conflicting:
            raise ValueError(f"Another exact third-round practical record needs review: {item}: {conflicting}")
        qnet = connection.execute(
            "SELECT qnet_code FROM qnet_catalog_map WHERE qualification_id=? "
            "ORDER BY qnet_code LIMIT 1", (identifier,),
        ).fetchone()
        event = empty_event(f"{SOURCE_ID}:{identifier}", SOURCE_ID,
                            source_row, current_name, {
                                "official_notice": NOTICE,
                                "pdf_sha256": SHA256,
                                "pdf_page": item["page"],
                                "source_row": item,
                                "broad_practical_event_id": broad[0],
                                "broad_practical_source_id": broad[1],
                                "registration_source_event_id": broad[0],
                                "component_only": True,
                                "result_date_inference": (
                                    "Q-Net official plan identifies all 120 rows as 필답형 실기; "
                                    "the plan maps centrally graded (including combined) practical "
                                    "exams to second results, 2027-12-31 for engineer round 3. "
                                    "The subject table does not repeat the result day per row."
                                ),
                                "result_evidence_pdf_pages": [2, 6, item["page"]],
                                "warning": "The written practical day may be adjusted; any work-based component can have another date.",
                            })
        event.update(
            source_record_id=f"Q-Net:2026-195:third:{item['page']}:{item['ordinal']}",
            source_record_url=NOTICE,
            qualification_id=identifier,
            qualification_code=qnet[0] if qnet else None,
            qualification_type="국가기술자격",
            exam_title=(f"2027년 정기 {item['grade']} 제3회 필답형 실기시험 "
                        "(작업형 등 다른 구성요소 별도 확인)"),
            exam_kind="국가기술자격 필답형 실기",
            round_label=f"2027년 정기 {item['grade']} 3회 필답형",
            phase="practical",
            phase_raw="필답형 실기",
            schedule_year="2027",
            schedule_year_basis="official_announcement",
            registration_start=broad[4],
            registration_end=broad[5],
            exam_date_raw=item["day"],
            exam_start=item["day"],
            exam_end=item["day"],
            exam_start_time=item["start_time"],
            result_date=RESULT_DATE,
        )
        result.append(event)
    ids = [event["id"] for event in result]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate Q-Net written practical subject")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--import", dest="do_import", action="store_true")
    parser.add_argument("--database", type=Path, default=DATABASE)
    args = parser.parse_args()
    with sqlite3.connect(args.database, timeout=30) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        events = build_events(connection)
        report = {
            "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
            "official_notice": NOTICE,
            "pdf_path": str(PDF.relative_to(ROOT)).replace("\\", "/"),
            "pdf_sha256": SHA256,
            "pdf_page_count": 24,
            "subject_count": len(events),
            "november_6": sum(e["exam_start"] == "2027-11-06" for e in events),
            "november_14": sum(e["exam_start"] == "2027-11-14" for e in events),
            "result_date": RESULT_DATE,
            "result_date_count": sum(e["result_date"] == RESULT_DATE for e in events),
            "result_date_basis": (
                "Official Q-Net plan pages 2 and 6: central grading, including combined tests, "
                "uses second announcement (2027-12-31) for engineer round 3. "
                "All 120 subject rows appear under the annex title '필답형 실기시험'; "
                "the result day is inferred by applying the official grading rule rather than "
                "printed next to each subject."
            ),
            "events": [{key: event[key] for key in (
                "id", "qualification_id", "qualification_name", "exam_start",
                "exam_start_time", "result_date", "round_label")}
                for event in events],
            "imported": args.do_import,
            "caveat": "Exact written practical component days only; broader practical windows and other components remain separate.",
        }
        if args.do_import:
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID,
                    "title": "Q-Net 2027년 정기 기사 제3회 필답형 실기시험 종목별 일정",
                    "provider": "한국산업인력공단",
                    "source_url": NOTICE,
                    "raw_path": str(PDF.relative_to(ROOT)).replace("\\", "/"),
                    "retrieved_at_kst": report["checked_at_kst"],
                    "source_modified_at": "2026-11-27",
                    "sha256": SHA256,
                    "rows": len(events),
                })
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.executemany(INSERT_EVENT, events)
        AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({key: report[key] for key in (
            "subject_count", "november_6", "november_14", "imported")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
