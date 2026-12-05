"""Validate and optionally import two previously empty 2026 national exams.

The default command is read-only. Pass --import --database PATH to write to a
specified database. The frozen sources and audit must agree before any write.
"""

from __future__ import annotations

import argparse
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import sqlite3

from bs4 import BeautifulSoup
import fitz

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
AUDIT = ROOT / "audit_national_empty_2026_20261206_agent.json"
KNA_ID = "NP:전문간호사"
LAB_ID = "NP:연구실안전관리사"


def frozen_bytes(source: dict) -> bytes:
    body = (ROOT / source["raw_path"]).read_bytes()
    if len(body) != source["bytes"] or hashlib.sha256(body).hexdigest() != source["sha256"]:
        raise ValueError(f"Frozen official source changed: {source['raw_path']}")
    return body


def iso(month: str, day: str) -> str:
    return date(2026, int(month), int(day)).isoformat()


def kna_dates(value: str) -> list[str]:
    return [iso(month, day) for month, day in re.findall(r"(\d{1,2})\.\s*(\d{1,2})\.", value)]


def kna_schedule(source: dict) -> tuple[list[dict], dict]:
    text = frozen_bytes(source).decode("utf-8")
    marker = re.search(r"paramsMap\.info\s*=\s*", text)
    if marker is None:
        raise ValueError("KNA schedule JSON is missing")
    cells, _ = json.JSONDecoder().raw_decode(text[marker.end():])
    if cells.get("mainTitle_text_1") != "2026년도 제23회 전문간호사 자격시험":
        raise ValueError("KNA exam identity or year changed")
    if "1차시험 면제자도 동일기간 응시원서 접수" not in cells.get("examApplication_extra_1", ""):
        raise ValueError("KNA shared application window scope changed")
    application = kna_dates(cells["examApplication_text_1"])
    if len(application) != 2:
        raise ValueError("KNA application window is ambiguous")
    mapping = [
        (1, "examPhaseOne_text_1", "examPhaseOneResult_text_1"),
        (2, "examPhaseTwo_text_1", "examFinalResult_text_1"),
    ]
    rows = []
    for stage, exam_key, result_key in mapping:
        exams, results = kna_dates(cells[exam_key]), kna_dates(cells[result_key])
        if len(exams) != 1 or len(results) != 1:
            raise ValueError(f"KNA stage {stage} exam or result is ambiguous")
        if "시험시간: 10:30 ~ " not in cells[exam_key]:
            raise ValueError(f"KNA stage {stage} exam start time changed")
        rows.append(dict(stage=stage, registration_start=application[0],
                         registration_end=application[1], exam_start=exams[0],
                         result_date=results[0]))
    fee_period = kna_dates(cells["examPhaseTwoFee_text_1"])
    if fee_period != ["2026-07-24", "2026-07-31"]:
        raise ValueError("KNA second-stage fee period changed")
    return rows, cells


def lab_schedule(source: dict) -> tuple[list[dict], list[str]]:
    body = frozen_bytes(source)
    document = fitz.open(stream=body, filetype="pdf")
    pages = [document[index].get_text() for index in (0, 3)]
    first, methods = pages
    if "과학기술정보통신부 공고 제2026-0350호" not in first:
        raise ValueError("MSIT notice number changed")
    if "2026년 제5회 연구실안전관리사 자격시험 시행계획 공고" not in first:
        raise ValueError("MSIT exam identity or year changed")
    if not all(value in methods for value in (
        "제1차 시험 : 선택형(4지선다형)", "제2차 시험 : 단답형·서술형",
        "제1차 시험시간 : 9:30 ~ 12:00", "제2차 시험시간 : 9:30 ~ 11:30",
    )):
        raise ValueError("MSIT written stage methods changed")
    blocks = [
        re.search(r"제1차시험\s*(.*?)\s*제2차시험", first, re.S),
        re.search(r"제2차시험\s*(.*?)\s*※", first, re.S),
    ]
    if any(block is None for block in blocks):
        raise ValueError("MSIT stage schedule blocks are missing")
    rows = []
    for stage, block in enumerate(blocks, start=1):
        values = re.findall(r"[‘’']26\.\s*(\d{1,2})\.\s*(\d{1,2})\.", block.group(1))
        if len(values) < 4:
            raise ValueError(f"MSIT stage {stage} has fewer than four dates")
        first_four = [iso(month, day) for month, day in values[:4]]
        rows.append(dict(zip(
            ("registration_start", "registration_end", "exam_start", "result_date"),
            first_four,
        ), stage=stage))
    return rows, pages


def checked_audit() -> tuple[dict, dict[str, tuple[list[dict], object]]]:
    audit = json.loads(AUDIT.read_text("utf-8"))
    qualifications = audit["qualifications"]
    if [entry["qualification_id"] for entry in qualifications] != [KNA_ID, LAB_ID]:
        raise ValueError("Audit qualification set changed")
    by_id = {}
    for entry in qualifications:
        qid = entry["qualification_id"]
        if qid == KNA_ID:
            parsed, raw = kna_schedule(entry["source"])
        else:
            parsed, raw = lab_schedule(entry["source"])
            final = frozen_bytes(entry["final_result_confirmation"]).decode("utf-8")
            normalized = re.sub(r"\s+", "", BeautifulSoup(final, "html.parser").get_text(" "))
            if "2026년제5회연구실안전관리사자격시험최종합격자공고" not in normalized:
                raise ValueError("MSIT final result announcement identity changed")
            if "2026년11월9일" not in normalized:
                raise ValueError("MSIT final result announcement date changed")
        for observed, expected in zip(parsed, entry["events"], strict=True):
            if observed != {key: value for key, value in expected.items() if key != "phase_raw"}:
                raise ValueError(f"Source does not match audit for {qid}: {observed}")
        if any(row["exam_start"] >= "2026-12-06" for row in parsed):
            raise ValueError(f"Historical backfill contains a future exam: {qid}")
        by_id[qid] = parsed, raw
    return audit, by_id


def make_events(audit: dict, parsed: dict[str, tuple[list[dict], object]]) -> list[dict]:
    events = []
    for entry in audit["qualifications"]:
        qid = entry["qualification_id"]
        rows, raw = parsed[qid]
        for row, expected in zip(rows, entry["events"], strict=True):
            stage = row["stage"]
            raw_cells = raw if qid == KNA_ID else {"schedule_page": raw[0][:2200],
                                                    "method_page": raw[1][:400]}
            event = empty_event(
                f"{entry['source_id']}:{stage}", entry["source_id"], stage,
                entry["name"], {"official_excerpt": raw_cells, "scope_note": entry["scope_note"]},
            )
            event.update(
                source_record_id=f"2026:{23 if qid == KNA_ID else 5}:{stage}",
                source_record_url=entry["source"]["url"],
                qualification_id=qid,
                qualification_type="국가전문자격",
                exam_title=("2026년도 제23회 전문간호사 자격시험" if qid == KNA_ID
                            else "2026년 제5회 연구실안전관리사 자격시험"),
                exam_kind="정기 자격시험",
                round_label=f"제{23 if qid == KNA_ID else 5}회 제{stage}차",
                phase="written",
                phase_raw=expected["phase_raw"],
                schedule_year="2026",
                schedule_year_basis="official_issuer_schedule",
                registration_start=row["registration_start"],
                registration_end=row["registration_end"],
                exam_date_raw=(raw[f"examPhase{'One' if stage == 1 else 'Two'}_text_1"].splitlines()[0].strip()
                               if qid == KNA_ID else row["exam_start"]),
                exam_start=row["exam_start"],
                exam_end=row["exam_start"],
                exam_start_time="10:30" if qid == KNA_ID else "09:30",
                result_date=row["result_date"],
            )
            events.append(event)
    return events


def verify_catalog(connection: sqlite3.Connection, audit: dict, events: list[dict]) -> None:
    for entry in audit["qualifications"]:
        identity = connection.execute(
            "SELECT name,family,managing_body FROM qualification WHERE id=?",
            (entry["qualification_id"],),
        ).fetchone()
        if tuple(identity or ()) != (entry["name"], "national_professional", entry["managing_body"]):
            raise ValueError(f"Catalog identity changed: {entry['qualification_id']}: {identity}")
    for event in events:
        other = connection.execute(
            "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
            "AND source_id<>? LIMIT 1",
            (event["qualification_id"], event["exam_start"], event["source_id"]),
        ).fetchone()
        if other:
            raise ValueError(f"Another source already saved this exam: {other[0]}")


def import_events(connection: sqlite3.Connection, audit: dict, events: list[dict]) -> None:
    verify_catalog(connection, audit, events)
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        for entry in audit["qualifications"]:
            source = entry["source"]
            upsert_source(connection, {
                "id": entry["source_id"], "title": source["title"],
                "provider": entry["managing_body"], "source_url": source["url"],
                "raw_path": source["raw_path"],
                "retrieved_at_kst": audit["checked_at_kst"],
                "source_modified_at": None, "sha256": source["sha256"], "rows": 2,
            })
            connection.execute("DELETE FROM exam_event WHERE source_id=?", (entry["source_id"],))
        for event in events:
            connection.execute(INSERT_EVENT, event)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("National exam backfill violates catalog foreign keys")
    count = connection.execute(
        "SELECT count(*) FROM exam_event WHERE source_id IN (?,?)",
        (audit["qualifications"][0]["source_id"], audit["qualifications"][1]["source_id"]),
    ).fetchone()[0]
    if count != 4:
        raise ValueError(f"Expected four saved stages, got {count}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    audit, parsed = checked_audit()
    events = make_events(audit, parsed)
    if args.do_import:
        with sqlite3.connect(args.database, timeout=30) as connection:
            import_events(connection, audit, events)
    else:
        with sqlite3.connect(f"file:{args.database.resolve()}?mode=ro", uri=True) as connection:
            verify_catalog(connection, audit, events)
    print(json.dumps({"imported": args.do_import,
                      "qualifications": [KNA_ID, LAB_ID],
                      "historical_events": len(events),
                      "future_events": 0}, ensure_ascii=True))


if __name__ == "__main__":
    main()
