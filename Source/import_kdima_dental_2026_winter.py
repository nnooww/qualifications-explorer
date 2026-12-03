"""Import grade-specific dental insurance claim exams from the issuer's 2026 image.

The official notice embeds a timetable image. Four remaining dates were
transcribed from that image, whose SHA-256 is pinned below. A changed image
must be reviewed before importing again.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
HTML = ROOT / "raw" / "kdima_dental_2026_notice.html"
IMAGE = ROOT / "raw" / "kdima_dental_2026_schedule.jpg"
AUDIT = ROOT / "audit_kdima_dental_2026_winter.json"
SOURCE_ID = "kdima-dental-2026-winter"
SOURCE_URL = "https://kdima.or.kr/bbs/board.php?bo_table=notice&wr_id=1571"
IMAGE_PATH = "/data/editor/2601/3d17c4500fc389d9c7cefbbc369028fa_2026"
HTML_SHA256 = "0133388e0f139775f1ebb7749c747794460965a21d33481a84d4b31483fa77e4"
IMAGE_SHA256 = "4bc2bea9d8ba68e7f48f04649a5ad3c33567474eb6ad7bac6b9418ec350dccf3"
QUALIFICATION_ID = "P:2015-006363"

# Dates and grades read from the issuer's image. The 2급 practical date lies
# in January 2027 even though it is part of the 2026 annual announcement.
REVIEWED_ROWS = (
    {"grade": "3급", "phase": "written", "phase_raw": "3급 필기", "round": "제89회", "exam_date": "2026-12-20"},
    {"grade": "2급", "phase": "written", "phase_raw": "2급 필기", "round": "제85회", "exam_date": "2026-12-20"},
    {"grade": "1급", "phase": "written", "phase_raw": "1급 서술", "round": "제29회", "exam_date": "2026-12-20"},
    {"grade": "2급", "phase": "practical", "phase_raw": "2급 실기", "round": None, "exam_date": "2027-01-17"},
)


def official_rows() -> tuple[dict, ...]:
    if hashlib.sha256(HTML.read_bytes()).hexdigest() != HTML_SHA256:
        raise ValueError("Official dental notice HTML changed; review before importing")
    if hashlib.sha256(IMAGE.read_bytes()).hexdigest() != IMAGE_SHA256:
        raise ValueError("Official dental schedule image changed; review before importing")
    page = BeautifulSoup(HTML.read_bytes(), "html.parser")
    embedded = page.select_one("#bo_v_con img[src]")
    if embedded is None or IMAGE_PATH not in embedded.get("src", ""):
        raise ValueError("Official notice no longer embeds the reviewed timetable image")
    for row in REVIEWED_ROWS:
        day = date.fromisoformat(row["exam_date"])
        if day < date(2026, 11, 25) or day > date(2027, 1, 17):
            raise ValueError("Reviewed date is outside the published winter timetable")
    return REVIEWED_ROWS


def catalog_identity(connection: sqlite3.Connection) -> dict:
    connection.row_factory = sqlite3.Row
    row = connection.execute(
        "SELECT id,name,grade,managing_body,status,registration_number,family "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,),
    ).fetchone()
    if row is None:
        raise ValueError("PQI dental qualification registration missing")
    identity = dict(row)
    if (identity["name"] != "치과보험청구사"
            or identity["registration_number"] != "2015-006363"
            or identity["managing_body"] != "대한치과건강보험협회"
            or identity["family"] != "private" or identity["status"] != "등록완료"
            or not all(grade in (identity["grade"] or "") for grade in ("1급", "2급", "3급"))):
        raise ValueError(f"PQI dental identity changed: {identity}")
    return identity


def build_events(rows: tuple[dict, ...], identity: dict) -> list[dict]:
    events = []
    for line, row in enumerate(rows, start=1):
        slug = f"{row['exam_date']}:{row['grade']}:{row['phase']}"
        event = empty_event(f"{SOURCE_ID}:{slug}", SOURCE_ID, line, identity["name"], row)
        event.update(
            source_record_id=slug, source_record_url=SOURCE_URL,
            qualification_id=identity["id"], qualification_type="등록민간자격",
            exam_title=f"치과보험청구사 {row['phase_raw']} {row['round'] or ''}".strip(),
            exam_kind="정기시험", round_label=f"{row['grade']} {row['round'] or ''}".strip(),
            phase=row["phase"], phase_raw=row["phase_raw"],
            schedule_year="2026", schedule_year_basis="official_issuer_schedule_image",
            exam_date_raw=f"{row['grade']} {row['phase_raw']} {row['exam_date']}",
            exam_start=row["exam_date"], exam_end=row["exam_date"],
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    source = {
        "id": SOURCE_ID, "title": "2026년 치과보험청구사 자격시험 일정",
        "provider": "대한치과건강보험협회", "source_url": SOURCE_URL,
        "raw_path": str(IMAGE.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_modified_at": None, "sha256": IMAGE_SHA256, "rows": len(events),
    }
    connection.execute("PRAGMA foreign_keys = ON")
    with connection:
        upsert_source(connection, source)
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    rows = official_rows()
    with sqlite3.connect(args.database, timeout=30) as connection:
        identity = catalog_identity(connection)
        events = build_events(rows, identity)
        if args.do_import:
            import_events(connection, events)
    args.audit_output.write_text(json.dumps({
        "source_url": SOURCE_URL, "qualification_id": QUALIFICATION_ID,
        "html_sha256": HTML_SHA256, "image_sha256": IMAGE_SHA256,
        "events": rows, "note": "Dates and grades transcribed from the hash-pinned official image.",
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events)}))


if __name__ == "__main__":
    main()
