"""Import the official 2026 법무사 second exam with its 2027 result date.

The exam was held on 2026-10-30/31; only its final result announcement is
upcoming. The default command validates archived Court Administration notices
and writes an audit. ``--import`` explicitly updates a catalog.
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
AUDIT = ROOT / "audit_scourt_law_scrivener_2026_result.json"
KST = timezone(timedelta(hours=9))
QID = "NP:법무사"
NAME = "법무사"
BODY = "법원행정처"
SOURCE_ID = "scourt-law-scrivener-2026-round32-second"
BASE_URL = "https://exam.scourt.go.kr/wex/EXSuperSvl"


def detail_url(list_id: str, root_id: str, counter: str) -> str:
    return (
        f"{BASE_URL}?cmd=ex100.EX100s02Cmd&bbsid=bbs&list={list_id}"
        f"&root={root_id}&parent=0&depth=0&counter={counter}&allRow=3293"
    )


SOURCES = {
    "initial": {
        "url": detail_url("3309", "103016", "16458"),
        "html": ("raw/scourt_law_scrivener_2026_32_plan.html", "8e3b1bca551a1464d2396ff73e1f17f4af4c69ddb94d307d2021284c0ec6fa13"),
        "hwp": ("raw/scourt_law_scrivener_2026_32_plan.hwp", "373c92a773f9705a0a9f0fed8ebb420d870a8f0d8d57f832b93e930449007c52"),
    },
    "amendment": {
        "url": detail_url("3415", "103122", "3341"),
        "html": ("raw/scourt_law_scrivener_2026_32_amendment.html", "9993cab5616067003f6820384945ee111ab90b744a4bdcac63ba4a6cf6aa585b"),
        "hwp": ("raw/scourt_law_scrivener_2026_32_amendment.hwp", "f6fe487ede8b8fbc388aa27fab9bbebc06668771949a4cf28384f7aad52f748d"),
    },
    "second": {
        "url": detail_url("3416", "103123", "5608"),
        "html": ("raw/scourt_law_scrivener_2026_32_second.html", "f6230d194bdc9c29742f5f6e572280620cee2ac56ba6e466f69e1b774c868cea"),
        "hwp": ("raw/scourt_law_scrivener_2026_32_second.hwp", "16251345b3dbcf605afaa4604d51748620b9ac1c2b4c51fe7091fb2cf13a4f7e"),
    },
}
DERIVED = (
    "raw/scourt_law_scrivener_2026_32_second_parsed.html",
    "8fb2fd82cabf56b741a43c1d477bc1ec3cd7fd7b25a08680e92fa4aa805ad2dc",
)


def checked_bytes(path_and_hash: tuple[str, str]) -> bytes:
    path, expected = path_and_hash
    raw = (ROOT / path).read_bytes()
    actual = hashlib.sha256(raw).hexdigest()
    if actual != expected:
        raise ValueError(f"Official Court archive SHA-256 changed: {path}: {actual}")
    return raw


def normalized_text(raw: bytes, encoding: str | None = None) -> str:
    text = raw.decode(encoding, errors="replace") if encoding else raw
    return re.sub(r"\s+", " ", BeautifulSoup(text, "html.parser").get_text(" ", strip=True))


def validate_sources() -> dict:
    pages = {}
    for label, source in SOURCES.items():
        page = checked_bytes(source["html"])
        document = checked_bytes(source["hwp"])
        if not document.startswith(bytes.fromhex("d0cf11e0a1b11ae1")):
            raise ValueError(f"{label} attachment is not an HWP OLE file")
        pages[label] = normalized_text(page, "euc-kr")

    if "제32회 법무사시험 시행계획 공고" not in pages["initial"]:
        raise ValueError("Initial official Court notice identity changed")
    if "변경 후: 2026. 9. 23.(수) ~ 10. 1.(목)" not in pages["amendment"]:
        raise ValueError("Court amended second-exam registration period changed")
    if "제32회 법무사 제1차 시험 합격자발표 안내 및 제2차 시험 시행계획 공고" not in pages["second"]:
        raise ValueError("Official second-exam notice identity changed")

    parsed = checked_bytes(DERIVED)
    text = normalized_text(parsed)
    expectations = {
        "notice": r"법원행정처 공고 제2026\s*[–-]\s*220\s*호",
        "exam": r"시험일자\s*:\s*2026\.\s*10\.\s*30\.\(금\)\s*~\s*10\.\s*31\.\(\s*토\)",
        "registration": r"접수기간\s*:\s*2026\.\s*9\.\s*23\.\(수\)\s*~\s*10\.\s*1\.\(목\)",
        "result": r"제2차 시험 합격자 발표일\s*:\s*2027\.\s*2\.\s*3\.\(수\)",
    }
    for field, pattern in expectations.items():
        if not re.search(pattern, text):
            raise ValueError(f"Court HWP conversion missing {field}")
    return {"official_notice": "법원행정처 공고 제2026-220호", "archive_sha256": {
        label: {kind: source[kind][1] for kind in ("html", "hwp")}
        for label, source in SOURCES.items()
    }}


def build_events() -> list[dict]:
    evidence = validate_sources()
    event = empty_event(
        f"{SOURCE_ID}:written", SOURCE_ID, 1, NAME,
        {
            "official_notice": evidence["official_notice"],
            "amendment_notice": "법원행정처 공고 제2026-219호",
            "future_milestone": "final_result_2027-02-03",
            "exam_already_held": True,
            "primary_source_sha256": evidence["archive_sha256"],
        },
    )
    event.update(
        source_record_id="COURT-2026-220",
        source_record_url=SOURCES["second"]["url"],
        qualification_id=QID,
        qualification_type="국가전문자격",
        exam_title="2026년 제32회 법무사 제2차 주관식 필기시험",
        exam_kind="자격시험",
        round_label="제32회 제2차",
        phase="written",
        phase_raw="제2차 주관식 필기시험",
        schedule_year="2026",
        schedule_year_basis="official_court_announcement",
        registration_start="2026-09-23",
        registration_end="2026-10-01",
        online_registration_raw="2026-09-23 09:00 ~ 2026-10-01 18:00",
        online_registration_start="2026-09-23",
        online_registration_end="2026-10-01",
        exam_date_raw="2026.10.30.(금) ~ 2026.10.31.(토)",
        exam_start="2026-10-30",
        exam_end="2026-10-31",
        result_date="2027-02-03",
    )
    return [event]


def verify_catalog(connection: sqlite3.Connection, events: list[dict]) -> None:
    identity = connection.execute(
        "SELECT family,name,managing_body FROM qualification WHERE id=?", (QID,),
    ).fetchone()
    if identity != ("national_professional", NAME, BODY):
        raise ValueError(f"Court qualification identity changed: {identity}")
    for event in events:
        duplicate = connection.execute(
            """SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=?
               AND exam_end=? AND round_label=? AND source_id<>?""",
            (QID, event["exam_start"], event["exam_end"], event["round_label"], SOURCE_ID),
        ).fetchone()
        if duplicate:
            raise ValueError(f"Exam already recorded by another source: {duplicate[0]}")


def import_events(connection: sqlite3.Connection, events: list[dict]) -> dict:
    verify_catalog(connection, events)
    before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    old = connection.execute("SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)).fetchone()[0]
    source = SOURCES["second"]
    raw_path = ROOT / source["hwp"][0]
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "제32회 법무사 제2차 시험 시행계획 및 합격자 발표",
            "provider": BODY,
            "source_url": source["url"],
            "raw_path": source["hwp"][0],
            "retrieved_at_kst": datetime.fromtimestamp(raw_path.stat().st_mtime, KST).isoformat(timespec="seconds"),
            "source_modified_at": "2026-09-23",
            "sha256": source["hwp"][1],
            "rows": len(events),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Foreign-key violation after Court schedule import")
        after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if after != before - old + len(events):
            raise ValueError("Unexpected event count after Court schedule import")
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
        "source_id": SOURCE_ID,
        "official_source_url": SOURCES["second"]["url"],
        "official_archive": SOURCES,
        "derived_hwp_html": {"path": DERIVED[0], "sha256": DERIVED[1]},
        "events": [{key: event[key] for key in (
            "id", "phase", "registration_start", "registration_end",
            "exam_start", "exam_end", "result_date", "source_record_url",
        )} for event in events],
        "import_applied": args.do_import,
        "import_outcome": outcome,
        "note": "제32회 제2차 시험은 이미 종료되었고, 2027-02-03 최종 합격 발표만 남아 있습니다.",
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"events": len(events), "import_applied": args.do_import, "outcome": outcome}, ensure_ascii=False))


if __name__ == "__main__":
    main()
