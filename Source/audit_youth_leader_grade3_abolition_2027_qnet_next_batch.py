"""Read-only audit of the 2027 youth leader grade-3 abolition and catalog impact."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
from pathlib import Path

from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw/qnet_youth_grade3_abolished_2027_qnet_next_batch.html"
AUDIT = ROOT / "audit_youth_leader_grade3_abolition_2027_qnet_next_batch.json"
NOTICE_URL = (
    "https://www.q-net.or.kr/man004.do?ARTL_SEQ=5265924&BOARD_ID=Q001"
    "&gId=66&gSite=L&id=man00402"
)
SHA256 = "155419f759c18e1c259787a7893c4d16e1fd878bf27a304a36ef611c45db3ff8"
IDS = ("NP:청소년지도사", "QN:S:9750", "QN:S:9751", "QN:S:9752")


def official_notice() -> dict:
    raw = RAW.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("Official Q-Net notice snapshot changed")
    text = re.sub(r"\s+", " ", BeautifulSoup(raw.decode("utf-8"), "html.parser").get_text(" ", strip=True))
    for phrase in (
        "2027년 1월 1일부터 청소년지도사 자격검정 제도가 변경됩니다",
        "청소년지도사 3급 자격등급 폐지",
        "기존 취득했던 3급은 유지",
        "청소년지도사 2급 필기·면접시험 폐지",
        "서류심사 대체",
        "청소년지도사 1급 필기시험 변경",
    ):
        if phrase not in text:
            raise ValueError(f"Official route-change phrase missing: {phrase}")
    return {
        "url": NOTICE_URL,
        "published_on": "2026-06-11",
        "effective_on": "2027-01-01",
        "raw_path": RAW.relative_to(ROOT).as_posix(),
        "sha256": SHA256,
        "findings": {
            "grade3": "3급 자격등급 폐지. 기존 취득자 자격은 유지.",
            "grade2": "2급 필기·면접시험 폐지, 서류심사로 대체.",
            "grade1": "1급 필기시험은 계속 시행하되 주관식 폐지.",
        },
    }


def catalog_snapshot() -> dict:
    sys.path.insert(0, str(ROOT / "web"))
    from search_index import search_matches, visible_qualification_sql

    with sqlite3.connect(f"file:{(ROOT / 'catalog.sqlite3').as_posix()}?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute(
            f"SELECT id,name,grade,managing_body,status,source_id FROM qualification "
            f"WHERE id IN ({','.join('?' for _ in IDS)}) ORDER BY id", IDS,
        ).fetchall()
        qualifications = [dict(row) for row in rows]
        if {row["id"] for row in qualifications} != set(IDS):
            raise ValueError("Catalog youth-leader IDs changed")
        parent = next(row for row in qualifications if row["id"] == IDS[0])
        grade3 = next(row for row in qualifications if row["id"] == IDS[3])
        if parent["grade"] != "1, 2, 3급" or grade3["status"] is not None:
            raise ValueError("Catalog already changed; reassess impact")

        events = {}
        for identifier in IDS:
            events[identifier] = [dict(row) for row in db.execute(
                "SELECT id,source_id,exam_title,phase_raw,exam_start,result_date "
                "FROM exam_event WHERE qualification_id=? ORDER BY exam_start,id",
                (identifier,),
            )]
        details = {identifier: db.execute(
            "SELECT COUNT(*) FROM qualification_detail WHERE qualification_id=?",
            (identifier,),
        ).fetchone()[0] for identifier in IDS}
        searches = {query: [row["id"] for row in search_matches(db, query)[:10]]
                    for query in ("청소년지도사", "청소년지도사3급", "3급 청소년지도사")}
        visible_status_rule = visible_qualification_sql(db)

    aliases = json.loads((ROOT / "web/search_aliases.json").read_text(encoding="utf-8"))
    explicit_aliases = [row for row in aliases if row.get("qualification_id") in IDS
                        or row.get("id") in IDS]
    return {
        "qualifications": qualifications,
        "events": events,
        "qualification_detail_row_counts": details,
        "search_before_change": searches,
        "explicit_search_alias_rows": explicit_aliases,
        "visibility_rule": visible_status_rule,
    }


def report() -> dict:
    return {
        "official_notice": official_notice(),
        "catalog_before_change": catalog_snapshot(),
        "proposed_reconciliation": {
            "do_not_change_before_effective_date": "On 2026-12-06 grade 3 remains valid and its 2026-12-07 interview is still upcoming. Do not hide its record or remove its search alias now.",
            "grade3_record_from_2027_01_01": "From the official 2027-01-01 effective date in KST, exclude QN:S:9752 from current exam discovery while retaining its historical database row, 2026 events, and existing holders' credential validity.",
            "parent_grade_from_2027_01_01": "From 2027-01-01 KST, display NP:청소년지도사 as 1, 2급 and generate aliases from that effective grade, while retaining the original source grade in the database.",
            "active_grades": "Keep QN:S:9750 and QN:S:9751 visible. Keep the official 2027 1급 written exam and 2급 document review events.",
            "build_note": "Apply the KST effective-date rule at read time in the search and API layer so a catalog rebuild neither hides grade 3 early nor restores its obsolete exam route in 2027.",
            "historical_note": "Existing 3급 holders retain their credentials; a hidden current search record is not a claim that past awards are invalid.",
            "shared_database_writes": 0,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    data = report()
    if args.verify:
        if json.loads(AUDIT.read_text(encoding="utf-8")) != data:
            raise ValueError("Stored audit differs from official snapshot or current read-only catalog")
    else:
        AUDIT.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"verified": args.verify, "grade3_abolished_2027": True,
                      "database_writes": 0}))


if __name__ == "__main__":
    main()
