"""Add a factual description from the exact Q-Net Korean teacher exam page.

    python fill_qnet_korean_teacher_exam_overview_20261201.py
    python fill_qnet_korean_teacher_exam_overview_20261201.py --apply
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from pathlib import Path

from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
SOURCE_AUDIT = ROOT / "audit_qnet_professional_overviews_20261201.json"
AUDIT = ROOT / "audit_qnet_korean_teacher_exam_overview_20261201.json"
QID = "QN:S:9660"
NAME = "한국어교육능력검정시험"
CODE = "9660"
SUMMARY = "한국어교원 3급 자격을 위한 검정시험입니다."
EXPECTED_TITLE = NAME + " 수행직무"
EVIDENCE = "한국어교원자격 3급"


def stage() -> dict:
    source_audit = json.loads(SOURCE_AUDIT.read_text(encoding="utf-8"))
    matches = [row for row in source_audit["rows"] if row["id"] == QID]
    if len(matches) != 1 or matches[0]["qnet_code"] != CODE:
        raise ValueError("Q-Net audit does not identify the exact qualification")
    source = matches[0]
    path = ROOT / source["source_raw_path"]
    content = path.read_bytes()
    sha = hashlib.sha256(content).hexdigest()
    if sha != source["source_sha256"]:
        raise ValueError("Official Q-Net source changed")
    soup = BeautifulSoup(content, "html.parser")
    sections = []
    for textarea in soup.select("textarea[id^=contents_text_]"):
        title = textarea.select_one("title")
        body = textarea.select_one("body")
        if title and body and title.get_text(" ", strip=True) == EXPECTED_TITLE:
            sections.append(body.get_text(" ", strip=True))
    if len(sections) != 1 or EVIDENCE not in sections[0]:
        raise ValueError("Q-Net duty text does not substantiate the summary")
    return {
        "id": QID, "name": NAME, "qnet_code": CODE,
        "source_url": source["source_url"],
        "source_raw_path": source["source_raw_path"],
        "source_sha256": sha, "source_section": EXPECTED_TITLE,
        "source_section_text": sections[0],
        "overview": SUMMARY, "applied": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    report = stage()
    if args.apply:
        old = json.loads(AUDIT.read_text(encoding="utf-8"))
        for key in ("id", "name", "qnet_code", "source_sha256", "overview"):
            if old.get(key) != report[key]:
                raise ValueError(f"Staged audit changed: {key}")
        with sqlite3.connect(DB, timeout=30) as db:
            db.execute("BEGIN IMMEDIATE")
            actual = db.execute("""
                SELECT q.id,q.name,q.family,q.overview,
                       m.qnet_code,m.qnet_name,m.qnet_qualgbcd
                  FROM qualification q JOIN qnet_catalog_map m
                    ON m.qualification_id=q.id WHERE q.id=?
            """, (QID,)).fetchone()
            if actual != (QID, NAME, "national_professional", None, CODE, NAME, "S"):
                raise ValueError(f"Catalog target changed: {actual}")
            db.execute("UPDATE qualification SET overview=? WHERE id=?", (SUMMARY, QID))
            db.commit()
        report["applied"] = True
    AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"id": QID, "applied": report["applied"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
