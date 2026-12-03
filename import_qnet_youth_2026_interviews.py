"""Import two still-upcoming 2026 youth credential interviews from Q-Net."""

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
AUDIT = ROOT / "audit_qnet_youth_2026_interviews.json"
SPECS = (
    {
        "name": "청소년상담사", "round": 25,
        "source_id": "qnet-youth-counselor-2026-interview",
        "url": "https://www.q-net.or.kr/man001.do?fromUrl=infoMain&gId=67&gSite=L",
        "raw_path": ROOT / "raw" / "qnet_youth_counselor_2026_site.html",
        "sha256": "6e055f1ff777f29a17aff2448e709055aed1370ba54ea726f6471cc0a2d2af02",
        "expected": ("2026-11-02", "2026-11-06", "2026-11-30", "2026-12-05",
                     "2026-12-23", "2027-02-22"),
    },
    {
        "name": "청소년지도사", "round": 34,
        "source_id": "qnet-youth-leader-2026-interview",
        "url": "https://www.q-net.or.kr/man001.do?gId=66&gSite=L&id=",
        "raw_path": ROOT / "raw" / "qnet_youth_leader_2026_site.html",
        "sha256": "9084e66ec30144f1c614ea27a4417a13741f8cd6c2d4509c2174a5d0f6b2e26c",
        "expected": ("2026-11-16", "2026-11-20", "2026-12-07", "2026-12-12",
                     "2026-12-30", "2027-02-27"),
    },
)


def _period(text: str) -> tuple[str, str]:
    match = re.fullmatch(r"(\d{4})\.(\d{2})\.(\d{2})\s*~\s*"
                         r"(\d{4})\.(\d{2})\.(\d{2})", text)
    if not match:
        raise ValueError(f"Unexpected Q-Net period: {text!r}")
    y1, m1, d1, y2, m2, d2 = match.groups()
    return f"{y1}-{m1}-{d1}", f"{y2}-{m2}-{d2}"


def official_row(spec: dict) -> dict:
    raw = spec["raw_path"].read_bytes()
    if hashlib.sha256(raw).hexdigest() != spec["sha256"]:
        raise ValueError(f"Q-Net {spec['name']} homepage snapshot changed")
    page = BeautifulSoup(raw, "html.parser")
    if page.title is None or page.title.get_text(" ", strip=True) != f"Q-Net {spec['name']}":
        raise ValueError("Unexpected Q-Net professional site identity")
    tab_labels = [a.get_text(" ", strip=True) for a in page.find_all("a")
                  if re.fullmatch(r"\d+회 (?:필기|면접)", a.get_text(" ", strip=True))]
    if tab_labels != [f"{spec['round']}회 필기", f"{spec['round']}회 면접"]:
        raise ValueError(f"Q-Net round/stage labels changed: {tab_labels}")
    tabs = page.select(".contTab#tab9")
    if len(tabs) != 1:
        raise ValueError("Expected a unique Q-Net interview schedule tab")
    fields = {}
    for section in tabs[0].select(".mBox .cont"):
        label = section.select_one(".cont_tit")
        value = section.select_one(".date")
        if label and value:
            fields[label.get_text(" ", strip=True)] = value.get_text(" ", strip=True)
    if not {"접수기간", "시험일정", "합격자발표기간"} <= fields.keys():
        raise ValueError(f"Missing Q-Net interview dates: {fields}")
    row = {
        "name": spec["name"], "round": spec["round"],
        "registration_start": _period(fields["접수기간"])[0],
        "registration_end": _period(fields["접수기간"])[1],
        "exam_start": _period(fields["시험일정"])[0],
        "exam_end": _period(fields["시험일정"])[1],
        "result_date": _period(fields["합격자발표기간"])[0],
        "result_date_end": _period(fields["합격자발표기간"])[1],
    }
    actual = tuple(row[key] for key in (
        "registration_start", "registration_end", "exam_start", "exam_end",
        "result_date", "result_date_end"))
    if actual != spec["expected"] or not (row["registration_end"] < row["exam_start"]
                                              <= row["exam_end"] < row["result_date"]):
        raise ValueError(f"Reviewed Q-Net interview dates changed: {row}")
    return row


def catalog_identity(connection: sqlite3.Connection, spec: dict, row: dict) -> str:
    identifier = f"NP:{spec['name']}"
    identity = connection.execute(
        "SELECT id,name,family,status,managing_body FROM qualification WHERE id=?",
        (identifier,),
    ).fetchone()
    if identity != (identifier, spec["name"], "national_professional", None,
                    "한국산업인력공단"):
        raise ValueError(f"Q-Net youth credential catalog identity changed: {identity}")
    if connection.execute(
        "SELECT 1 FROM exam_event WHERE qualification_id=? AND exam_start=? "
        "AND phase=? AND source_id<>? LIMIT 1",
        (identifier, row["exam_start"], "practical_or_oral", spec["source_id"]),
    ).fetchone():
        raise ValueError("Another source already describes this Q-Net interview")
    return identifier


def build_event(spec: dict, row: dict, identifier: str) -> dict:
    event = empty_event(f"{spec['source_id']}:1", spec["source_id"], 1,
                        spec["name"], row)
    event.update(
        source_record_id=f"{spec['round']}:interview", source_record_url=spec["url"],
        qualification_id=identifier, qualification_type="국가전문자격",
        exam_title=f"2026년 제{spec['round']}회 {spec['name']} 면접",
        exam_kind="국가전문자격시험", round_label=f"제{spec['round']}회",
        phase="practical_or_oral", phase_raw="면접",
        schedule_year="2026", schedule_year_basis="official_qnet_homepage",
        registration_start=row["registration_start"],
        registration_end=row["registration_end"],
        online_registration_raw=(f"{row['registration_start']}~{row['registration_end']}"),
        online_registration_start=row["registration_start"],
        online_registration_end=row["registration_end"],
        exam_date_raw=f"{row['exam_start']}~{row['exam_end']}",
        exam_start=row["exam_start"], exam_end=row["exam_end"],
        result_date=row["result_date"], result_date_end=row["result_date_end"],
    )
    return event


def import_events(connection: sqlite3.Connection, items: list[tuple[dict, dict]]) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        for spec, event in items:
            upsert_source(connection, {
                "id": spec["source_id"],
                "title": f"2026년도 제{spec['round']}회 {spec['name']} 면접 일정",
                "provider": "한국산업인력공단", "source_url": spec["url"],
                "raw_path": str(spec["raw_path"].relative_to(ROOT)).replace("\\", "/"),
                "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
                "source_modified_at": None, "sha256": spec["sha256"], "rows": 1,
            })
            connection.execute("DELETE FROM exam_event WHERE source_id=?", (spec["source_id"],))
            connection.execute(INSERT_EVENT, event)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    rows = [(spec, official_row(spec)) for spec in SPECS]
    with sqlite3.connect(args.database, timeout=60) as connection:
        items = [(spec, build_event(spec, row, catalog_identity(connection, spec, row)))
                 for spec, row in rows]
        if args.do_import:
            import_events(connection, items)
    args.audit_output.write_text(json.dumps({
        "records": [{"source_url": spec["url"], "source_sha256": spec["sha256"],
                     "qualification_id": f"NP:{spec['name']}", "row": row}
                    for spec, row in rows],
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(items)}))


if __name__ == "__main__":
    main()
