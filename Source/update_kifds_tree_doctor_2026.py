"""Refresh the tree doctor issuer and short factual description from KIFDS."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
EXAM_INFO = ROOT / "raw" / "kifds_tree_doctor_exam_info_20261201.html"
INTRO = ROOT / "raw" / "kifds_tree_doctor_intro_20261201.html"
AUDIT = ROOT / "audit_kifds_tree_doctor_info_20261201.json"
INFO_URL = "https://namudr.kifds.or.kr/intro/ExamInfo.do?MENU_ID=A-01-01"
INTRO_URL = "https://namudr.kifds.or.kr/intro/ExamIntro.do?MENU_ID=A-01-00"
INFO_SHA256 = "013284dd942b3fd8e5d1792746bc6d1788fda4ecc001efc6b77825c913f02f85"
INTRO_SHA256 = "4bc4ba5555d886846af84db6eb07e25f85773c3a9d2e12c621c2f7e3f6f36662"
QUALIFICATION_ID = "NP:나무의사"
CURRENT_ISSUER = "한국산림재난안전기술공단"
CURRENT_WEBSITE = "https://namudr.kifds.or.kr/"
OVERVIEW = (
    "나무의사는 수목 피해를 진단하고 처방하며, 피해 예방과 진료를 담당합니다. "
    "양성기관 교육을 이수한 뒤 자격시험에 합격해야 합니다."
)


def verify_sources() -> None:
    for path, digest in ((EXAM_INFO, INFO_SHA256), (INTRO, INTRO_SHA256)):
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Official KIFDS page changed: {path.name}")
    info = BeautifulSoup(EXAM_INFO.read_bytes(), "html.parser").get_text(" ", strip=True)
    intro = BeautifulSoup(INTRO.read_bytes(), "html.parser").get_text(" ", strip=True)
    if not all(value in info for value in (
        "자격명 : 나무의사",
        "자격발급기관 : 한국산림재난안전기술공단(KIFDS)",
        "기관명 : 한국산림재난안전기술공단(KIFDS)",
    )):
        raise ValueError("Current KIFDS qualification or issuer evidence missing")
    if not all(value in intro for value in (
        "수목의 피해를 진단·처방",
        "나무의사 양성기관",
        "자격시험 합격",
    )):
        raise ValueError("Tree doctor role or training evidence missing")


def apply(connection: sqlite3.Connection) -> dict:
    identity = connection.execute(
        "SELECT id,name,family,managing_body,website,overview "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    if not identity or identity[:3] != (QUALIFICATION_ID, "나무의사", "national_professional"):
        raise ValueError(f"Catalog identity changed: {identity}")
    if identity[3] not in {"한국임업진흥원", CURRENT_ISSUER}:
        raise ValueError(f"Unexpected existing tree doctor issuer: {identity[3]}")
    if identity[4] not in {"https://namudr.kofpi.or.kr", CURRENT_WEBSITE}:
        raise ValueError(f"Unexpected existing tree doctor website: {identity[4]}")
    if identity[5] not in {None, "", OVERVIEW}:
        raise ValueError("Existing tree doctor overview needs manual review")
    with connection:
        connection.execute(
            "UPDATE qualification SET managing_body=?,website=?,overview=? "
            "WHERE id=? AND name=? AND family='national_professional'",
            (CURRENT_ISSUER, CURRENT_WEBSITE, OVERVIEW,
             QUALIFICATION_ID, "나무의사"),
        )
    return {
        "before": {"managing_body": identity[3], "website": identity[4], "overview": identity[5]},
        "after": {"managing_body": CURRENT_ISSUER, "website": CURRENT_WEBSITE,
                  "overview": OVERVIEW},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    verify_sources()
    result = None
    if args.apply:
        with sqlite3.connect(args.database, timeout=30) as connection:
            result = apply(connection)
    AUDIT.write_text(json.dumps({
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "qualification_id": QUALIFICATION_ID,
        "sources": [
            {"url": INFO_URL, "raw_path": str(EXAM_INFO.relative_to(ROOT)), "sha256": INFO_SHA256},
            {"url": INTRO_URL, "raw_path": str(INTRO.relative_to(ROOT)), "sha256": INTRO_SHA256},
        ],
        "applied": args.apply, "change": result,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"applied": args.apply, "updated": bool(result)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
