"""Evidence-gated, two-row correction for qualification managing bodies.

Default action only prints the intended changes. ``--capture`` stores official
source bytes; ``--apply-db PATH`` must be explicitly passed by an integrator.
"""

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
RAW_DIR = ROOT / "raw" / "two_manager_corrections_20261206_agent"
AUDIT = ROOT / "audit_two_manager_corrections_20261206_agent.json"
SOURCES = {
    "funeral_current_law": "https://law.go.kr/LSW/lsLinkCommonInfo.do?chrClsCd=010202&lsJoLnkSeq=1032584469",
    "funeral_government24": "https://www.gov.kr/mw/AA020InfoCappView.do?CappBizCD=13520000008",
    "childcare_current_law": "https://www.law.go.kr/LSW/lsInfoP.do?ancYnChk=0&lsId=000191",
    "childcare_current_guide": "https://chrd.childcare.go.kr/ctis/community/common/DownloadBoardFile.jsp?ATCHMNFLSEQ=1&BBSGB=641&BID=113084",
    "childcare_qualification_page": "https://chrd.childcare.go.kr/ctis/content/tch_kind_01_0.jsp",
}
CORRECTIONS = (
    ("NP:장례지도사", "장례지도사", "신고된 교육기관", "시·도지사"),
    ("NP:보육교사", "보육교사", "한국보육진흥원", "한국영유아보육·교육진흥원"),
)


def _text(data: bytes, path: Path) -> str:
    if path.suffix == ".pdf":
        with fitz.open(stream=data, filetype="pdf") as doc:
            return doc[12].get_text()
    return " ".join(BeautifulSoup(data, "html.parser").stripped_strings)


def capture() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    sources = {}
    for key, url in SOURCES.items():
        response = requests.get(url, timeout=35, headers={"User-Agent": "Mozilla/5.0"})
        response.raise_for_status()
        suffix = ".pdf" if "pdf" in response.headers.get("Content-Type", "").lower() else ".html"
        path = RAW_DIR / f"{key}{suffix}"
        path.write_bytes(response.content)
        sources[key] = {
            "url": url,
            "raw_path": path.relative_to(ROOT).as_posix(),
            "sha256": hashlib.sha256(response.content).hexdigest(),
            "bytes": len(response.content),
            "http_status": response.status_code,
        }
    now = datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds")
    audit = {
        "captured_at_kst": now,
        "decision": "Two managing_body labels only. No exam-event import; both credentials are acquired without a shared dated national exam.",
        "corrections": [
            {"qualification_id": qid, "exact_name": name, "old": old, "new": new}
            for qid, name, old, new in CORRECTIONS
        ],
        "evidence": {
            "NP:장례지도사": "Current law Art. 29-2(2)-(3): licensed funeral education institution delivers training; provincial/metropolitan governor conducts no-exam qualification review and issues certificate. Government24 also describes filing to governor.",
            "NP:보육교사": "Current Child Care Act Art. 22(1): Minister of Education has statutory certificate authority. Current official childcare qualification guide states 한국영유아보육·교육진흥원 performs qualification review and certificate issuance as operating institution; current portal gives the same name. This field names that operating institution, not the Minister.",
        },
        "source_scope": "The current law and portal were checked on 2026-12-06. The Child Care Act direct HTML is a JavaScript shell with the current effective-date heading; the official 2026 childcare qualification PDF page 13 contains the operative issuing-authority and delegated-operator text. The issuing entity and training provider are separate. Do not substitute a college exam or education schedule for a national certification test.",
        "childcare_guide_pdf_page": 13,
        "sources": sources,
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    verify()


def verify() -> dict:
    audit = json.loads(AUDIT.read_text(encoding="utf-8"))
    for key, source in audit["sources"].items():
        path = ROOT / source["raw_path"]
        data = path.read_bytes()
        assert len(data) == source["bytes"], key
        assert hashlib.sha256(data).hexdigest() == source["sha256"], key
        text = _text(data, path)
        if key == "funeral_current_law":
            assert "제29조의2" in text and "무시험검정" in text and "시ㆍ도지사" in text
        if key == "funeral_government24":
            assert "장례지도사 자격증 발급" in text and "시·도지사" in text
        if key == "childcare_current_law":
            assert "영유아보육법 [시행 2026. 11. 20.]" in text
        if key == "childcare_current_guide":
            with fitz.open(stream=data, filetype="pdf") as doc:
                page = doc[12].get_text()
                assert "교육부 장관" in page and "교부기관：한국영유아보육·교육진흥원" in page
                assert "무시험" in page
        if key in {"childcare_current_guide", "childcare_qualification_page"}:
            assert "한국영유아보육·교육진흥원" in text
    return audit


def apply_corrections(db_path: Path) -> int:
    verify()
    changed = 0
    with closing(sqlite3.connect(db_path)) as db:
        with db:
            db.execute("BEGIN IMMEDIATE")
            rows = {}
            for qid, name, old, new in CORRECTIONS:
                row = db.execute("SELECT name, managing_body FROM qualification WHERE id=?", (qid,)).fetchone()
                if row is None or row[0] != name or row[1] not in (old, new):
                    raise AssertionError(f"Unexpected qualification row for {qid}: {row}")
                rows[qid] = row[1]
            for qid, _, old, new in CORRECTIONS:
                if rows[qid] == old:
                    result = db.execute("UPDATE qualification SET managing_body=? WHERE id=? AND managing_body=?", (new, qid, old))
                    assert result.rowcount == 1
                    changed += 1
    return changed


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--capture", action="store_true")
    group.add_argument("--verify", action="store_true")
    group.add_argument("--apply-db", type=Path, metavar="PATH")
    args = parser.parse_args()
    if args.capture:
        capture()
        print(f"Captured and verified {len(SOURCES)} official sources")
    elif args.verify:
        verify()
        print(f"Verified {len(SOURCES)} official source hashes and anchors")
    elif args.apply_db:
        print(f"Corrected {apply_corrections(args.apply_db)} rows in {args.apply_db}")
    else:
        for qid, _, old, new in CORRECTIONS:
            print(f"{qid}: {old} -> {new}")
