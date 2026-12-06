"""One-row, evidence-gated correction of the childcare-director operator label."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import fitz
import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
RAW_DIR = ROOT / "raw" / "childcare_director_manager_20261206_agent"
AUDIT = ROOT / "audit_childcare_director_manager_20261206_agent.json"
SOURCES = {
    "current_director_requirements": "https://chrd.childcare.go.kr/ctis/content/fcl_kind_01_1.jsp",
    "current_childcare_qualification_guide": "https://chrd.childcare.go.kr/ctis/community/common/DownloadBoardFile.jsp?ATCHMNFLSEQ=1&BBSGB=641&BID=113084",
}
ID = "NP:어린이집원장"
NAME = "어린이집원장"
OLD = "한국보육진흥원"
NEW = "한국영유아보육·교육진흥원"


def capture() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    sources = {}
    for key, url in SOURCES.items():
        response = requests.get(url, timeout=35, headers={"User-Agent": "Mozilla/5.0"})
        response.raise_for_status()
        suffix = ".pdf" if response.content.startswith(b"%PDF") else ".html"
        path = RAW_DIR / f"{key}{suffix}"
        path.write_bytes(response.content)
        sources[key] = {"url": url, "raw_path": path.relative_to(ROOT).as_posix(),
                        "sha256": hashlib.sha256(response.content).hexdigest(),
                        "bytes": len(response.content), "http_status": response.status_code}
    AUDIT.write_text(json.dumps({
        "captured_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "qualification_id": ID, "name": NAME, "old_managing_body": OLD, "new_managing_body": NEW,
        "decision": "Update the site's operating certificate-issuer label only. The Minister of Education retains the statutory qualification authority.",
        "official_evidence": "Current qualification guide p.13 names 한국영유아보육·교육진흥원 as the operator for childcare teacher and center-director qualification review and certificate issuance. Current center-director requirements page carries the same agency footer and document submission route.",
        "source_pages": {"current_childcare_qualification_guide": [13, 20, 30]},
        "sources": sources,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    verify()


def verify() -> dict:
    audit = json.loads(AUDIT.read_text(encoding="utf-8"))
    assert (audit["qualification_id"], audit["old_managing_body"], audit["new_managing_body"]) == (ID, OLD, NEW)
    for key, source in audit["sources"].items():
        path = ROOT / source["raw_path"]
        data = path.read_bytes()
        assert len(data) == source["bytes"] and hashlib.sha256(data).hexdigest() == source["sha256"], key
        if key == "current_director_requirements":
            text = " ".join(BeautifulSoup(data, "html.parser").stripped_strings)
            assert "어린이집원장" in text and NEW in text
        else:
            with fitz.open(stream=data, filetype="pdf") as doc:
                page13 = doc[12].get_text()
                page20 = doc[19].get_text()
                assert "어린이집 원장" in page13 and "교부기관：" + NEW in page13
                assert "어린이집 원장" in page20 and "자격증 발급" in page20
    return audit


def apply_correction(db_path: Path) -> int:
    verify()
    with closing(sqlite3.connect(db_path)) as db:
        with db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT name, managing_body FROM qualification WHERE id=?", (ID,)).fetchone()
            if row is None or row[0] != NAME or row[1] not in (OLD, NEW):
                raise AssertionError(f"Unexpected row for {ID}: {row}")
            if row[1] == NEW:
                return 0
            result = db.execute("UPDATE qualification SET managing_body=? WHERE id=? AND managing_body=?", (NEW, ID, OLD))
            assert result.rowcount == 1
            return 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--capture", action="store_true")
    group.add_argument("--verify", action="store_true")
    group.add_argument("--apply-db", type=Path, metavar="PATH")
    args = parser.parse_args()
    if args.capture:
        capture()
        print("Captured and verified two official sources")
    elif args.verify:
        verify()
        print("Verified official source hashes and operator labels")
    elif args.apply_db:
        print(f"Corrected {apply_correction(args.apply_db)} row in {args.apply_db}")
    else:
        print(f"{ID}: {OLD} -> {NEW}")
