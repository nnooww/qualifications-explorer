"""Import official exam schedules into the existing qualification catalog.

Run: python build_exam_events.py
Optionally add --include-qnet after a complete Q-Net JSONL snapshot is ready.
The source CSV row/JSON payload is retained verbatim for audit. `schedule_year`
means the source's announced exam cycle; it need not equal the exam date year.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sqlite3
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
MANIFEST = ROOT / "manifest.json"
QNET_JSONL = ROOT / "raw" / "qnet_schedule_2026.jsonl"
QNET_MANIFEST = ROOT / "qnet_manifest.json"
STATIC_SLUGS = ("health_exam_schedule", "data_qualification_schedule")
QNET_SOURCE_ID = "qnet-legacy-2026"
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
COMPACT_DATE = re.compile(r"^\d{8}$")
DATE_RANGE = re.compile(r"^(\d{4}-\d{2}-\d{2})\s*~\s*(\d{4}-\d{2}-\d{2})$")


def clean(value: str | None) -> str | None:
    if value is None:
        return None
    value = str(value).strip()
    return value or None


def iso_date(value: str | None) -> str | None:
    value = clean(value)
    if not value:
        return None
    if ISO_DATE.fullmatch(value):
        return value
    if COMPACT_DATE.fullmatch(value):
        return f"{value[:4]}-{value[4:6]}-{value[6:8]}"
    return None


def period(value: str | None) -> tuple[str | None, str | None]:
    value = clean(value)
    if not value:
        return None, None
    match = DATE_RANGE.fullmatch(value)
    if match:
        return match.group(1), match.group(2)
    day = iso_date(value)
    return day, day


def phase_from_text(*values: str | None) -> tuple[str, str | None]:
    text = " ".join(value or "" for value in values)
    if "실기" in text:
        return "practical", "실기"
    if "필기" in text:
        return "written", "필기"
    return "unspecified", None


def create_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS exam_event (
            id TEXT PRIMARY KEY,
            source_id TEXT NOT NULL REFERENCES source_dataset(id),
            source_row INTEGER NOT NULL,
            source_record_id TEXT,
            source_record_url TEXT,
            qualification_id TEXT REFERENCES qualification(id),
            qualification_code TEXT,
            qualification_name TEXT NOT NULL,
            qualification_type TEXT,
            exam_title TEXT,
            exam_kind TEXT,
            round_label TEXT,
            phase TEXT NOT NULL CHECK (phase IN
                ('written', 'practical', 'practical_or_oral', 'unspecified')),
            phase_raw TEXT,
            schedule_year TEXT,
            schedule_year_basis TEXT NOT NULL,
            registration_start TEXT,
            registration_end TEXT,
            online_registration_raw TEXT,
            online_registration_start TEXT,
            online_registration_end TEXT,
            in_person_registration_raw TEXT,
            in_person_registration_start TEXT,
            in_person_registration_end TEXT,
            exam_date_raw TEXT,
            exam_start TEXT,
            exam_end TEXT,
            exam_start_time TEXT,
            exam_location TEXT,
            admission_ticket_available_on TEXT,
            result_date TEXT,
            result_date_end TEXT,
            raw_payload_json TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS exam_event_name_idx
            ON exam_event(qualification_name);
        CREATE INDEX IF NOT EXISTS exam_event_year_phase_idx
            ON exam_event(schedule_year, phase);
        CREATE INDEX IF NOT EXISTS exam_event_date_idx
            ON exam_event(exam_start);
        CREATE INDEX IF NOT EXISTS exam_event_qualification_date_idx
            ON exam_event(qualification_id, exam_start);
        CREATE INDEX IF NOT EXISTS exam_event_source_idx
            ON exam_event(source_id, source_row);
        """
    )


def upsert_source(connection: sqlite3.Connection, source: dict) -> None:
    connection.execute(
        """INSERT INTO source_dataset (
            id, title, provider, source_url, raw_path, retrieved_at_kst,
            source_modified_at, sha256, raw_row_count
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            title=excluded.title,
            provider=excluded.provider,
            source_url=excluded.source_url,
            raw_path=excluded.raw_path,
            retrieved_at_kst=excluded.retrieved_at_kst,
            source_modified_at=excluded.source_modified_at,
            sha256=excluded.sha256,
            raw_row_count=excluded.raw_row_count""",
        (
            source["id"], source["title"], source["provider"],
            source["source_url"], source["raw_path"],
            source["retrieved_at_kst"], source.get("source_modified_at"),
            source["sha256"], source["rows"],
        ),
    )


def empty_event(identifier: str, source_id: str, line: int, name: str, raw: dict) -> dict:
    return {
        "id": identifier,
        "source_id": source_id,
        "source_row": line,
        "source_record_id": None,
        "source_record_url": None,
        "qualification_id": None,
        "qualification_code": None,
        "qualification_name": name,
        "qualification_type": None,
        "exam_title": None,
        "exam_kind": None,
        "round_label": None,
        "phase": "unspecified",
        "phase_raw": None,
        "schedule_year": None,
        "schedule_year_basis": "unknown",
        "registration_start": None,
        "registration_end": None,
        "online_registration_raw": None,
        "online_registration_start": None,
        "online_registration_end": None,
        "in_person_registration_raw": None,
        "in_person_registration_start": None,
        "in_person_registration_end": None,
        "exam_date_raw": None,
        "exam_start": None,
        "exam_end": None,
        "exam_start_time": None,
        "exam_location": None,
        "admission_ticket_available_on": None,
        "result_date": None,
        "result_date_end": None,
        "raw_payload_json": json.dumps(raw, ensure_ascii=False, sort_keys=True),
    }


EVENT_COLUMNS = tuple(empty_event("", "", 0, "", {}).keys())
INSERT_EVENT = (
    f"INSERT INTO exam_event ({', '.join(EVENT_COLUMNS)}) VALUES "
    f"({', '.join(':' + name for name in EVENT_COLUMNS)})"
)


def static_rows(source: dict):
    path = ROOT / source["raw_path"]
    with path.open("r", encoding=source["encoding"], newline="") as handle:
        yield from enumerate(csv.DictReader(handle), start=2)


def health_event(source: dict, line: int, raw: dict) -> dict:
    name = clean(raw["직종"])
    if not name:
        raise ValueError(f"Health schedule row {line} has no qualification name")
    event = empty_event(f"{source['id']}:{line}", source["id"], line, name, raw)
    online = clean(raw["온라인접수기간"])
    in_person = clean(raw["방문접수기간"])
    online_start, online_end = period(online)
    person_start, person_end = period(in_person)
    exam_date = clean(raw["시험일"])
    exam_start, exam_end = period(exam_date)
    phase, phase_raw = phase_from_text(raw["직종"], raw["시험명"])
    event.update(
        source_record_id=f"{raw['연도']}:{raw['회차']}:{name}",
        exam_title=clean(raw["시험명"]),
        round_label=clean(raw["회차"]),
        phase=phase,
        phase_raw=phase_raw,
        schedule_year=clean(raw["연도"]),
        schedule_year_basis="source_field",
        registration_start=online_start or person_start,
        registration_end=online_end or person_end,
        online_registration_raw=online,
        online_registration_start=online_start,
        online_registration_end=online_end,
        in_person_registration_raw=in_person,
        in_person_registration_start=person_start,
        in_person_registration_end=person_end,
        exam_date_raw=exam_date,
        exam_start=exam_start,
        exam_end=exam_end,
        admission_ticket_available_on=iso_date(raw["응시표출력일"]),
        result_date=iso_date(raw["합격자발표예정일"]),
    )
    return event


def data_event(source: dict, line: int, raw: dict) -> dict:
    name = clean(raw["시험명"])
    if not name:
        raise ValueError(f"Data qualification schedule row {line} has no exam name")
    event = empty_event(f"{source['id']}:{line}", source["id"], line, name, raw)
    exam_date = clean(raw["시험일"])
    exam_start, exam_end = period(exam_date)
    phase, _ = phase_from_text(raw["시험유형"])
    event.update(
        source_record_id=clean(raw["순번"]),
        exam_title=name,
        exam_kind=clean(raw["시험구분"]),
        round_label=clean(raw["회차"]),
        phase=phase,
        phase_raw=clean(raw["시험유형"]),
        schedule_year=exam_start[:4] if exam_start else None,
        schedule_year_basis="exam_date_inferred",
        registration_start=iso_date(raw["접수시작일"]),
        registration_end=iso_date(raw["접수마감일"]),
        exam_date_raw=exam_date,
        exam_start=exam_start,
        exam_end=exam_end,
        exam_start_time=clean(raw["시험시작시간"]),
        exam_location=clean(raw["시험장소"]),
        result_date=iso_date(raw["합격자발표일"]),
    )
    return event


def import_static(connection: sqlite3.Connection, source: dict, adapter) -> int:
    upsert_source(connection, source)
    connection.execute("DELETE FROM exam_event WHERE source_id = ?", (source["id"],))
    count = 0
    for line, raw in static_rows(source):
        connection.execute(INSERT_EVENT, adapter(source, line, raw))
        count += 1
    if count != source["rows"]:
        raise ValueError(f"{source['slug']} row count changed: {count} != {source['rows']}")
    return count


def qnet_events(line: int, raw: dict):
    schedule = raw.get("schedule") or {}
    if not isinstance(schedule, dict):
        raise ValueError(f"Q-Net JSONL line {line} has no schedule object")
    schedule = {str(k).lower(): clean(v) for k, v in schedule.items()}
    code = clean(raw.get("jmcd"))
    name = clean(raw.get("qualification_name"))
    if not code or not name:
        raise ValueError(f"Q-Net JSONL line {line} has no qualification code or name")
    item_index = raw.get("source_item_index")
    if item_index is None:
        item_index = line
    base_id = f"{QNET_SOURCE_ID}:{code}:{item_index}"
    year = schedule.get("implyy") or "2026"
    year_basis = "source_field" if schedule.get("implyy") else "requested_year"
    common = {
        "source_record_id": f"{code}:{item_index}",
        "source_record_url": clean(raw.get("source_url")),
        "qualification_code": code,
        "qualification_type": clean(raw.get("qualification_type")),
        "exam_title": schedule.get("description") or schedule.get("implplannm"),
        "round_label": schedule.get("implseq") or schedule.get("implplannm"),
        "schedule_year": year,
        "schedule_year_basis": year_basis,
    }
    parts = (
        ("written", "필기", "doc"),
        ("practical_or_oral", "실기/면접", "prac"),
    )
    for phase, phase_raw, prefix in parts:
        reg_start = schedule.get(prefix + "regstartdt")
        reg_end = schedule.get(prefix + "regenddt")
        exam_start = schedule.get(prefix + "examstartdt")
        exam_end = schedule.get(prefix + "examenddt")
        pass_start = schedule.get(prefix + "passstartdt") or schedule.get(prefix + "passdt")
        pass_end = schedule.get(prefix + "passenddt")
        if not any((reg_start, reg_end, exam_start, exam_end, pass_start, pass_end)):
            continue
        event = empty_event(f"{base_id}:{phase}", QNET_SOURCE_ID, line, name, raw)
        event.update(
            **common,
            phase=phase,
            phase_raw=phase_raw,
            registration_start=iso_date(reg_start),
            registration_end=iso_date(reg_end),
            exam_date_raw=(f"{exam_start} ~ {exam_end}" if exam_start and exam_end
                           and exam_start != exam_end else exam_start),
            exam_start=iso_date(exam_start),
            exam_end=iso_date(exam_end) or iso_date(exam_start),
            result_date=iso_date(pass_start),
            result_date_end=iso_date(pass_end),
        )
        yield event


def import_qnet(connection: sqlite3.Connection) -> tuple[int, int]:
    if not QNET_JSONL.exists() or not QNET_MANIFEST.exists():
        raise FileNotFoundError("Q-Net JSONL and qnet_manifest.json are required")
    qnet_manifest = json.loads(QNET_MANIFEST.read_text(encoding="utf-8"))
    if (qnet_manifest.get("completed_codes") != qnet_manifest.get("requested_codes")
            or qnet_manifest.get("failed_codes")):
        raise ValueError("Q-Net collection is incomplete; resume collect_qnet.py first")
    raw_bytes = QNET_JSONL.read_bytes()
    if not raw_bytes.endswith(b"\n"):
        raise ValueError("Q-Net JSONL appears incomplete (no final newline)")
    digest = hashlib.sha256(raw_bytes).hexdigest()
    lines = raw_bytes.decode("utf-8").splitlines()
    records = [json.loads(text) for text in lines if text.strip()]
    if len(records) != qnet_manifest.get("schedule_rows"):
        raise ValueError("Q-Net JSONL row count disagrees with qnet_manifest.json")
    retrieved = clean(records[-1].get("retrieved_at_kst")) if records else None
    if not retrieved:
        raise ValueError("Q-Net JSONL lacks retrieval time")
    source = {
        "id": QNET_SOURCE_ID,
        "title": "Q-Net 국가기술자격 종목별 2026 시험정보 초기 스냅샷",
        "provider": "한국산업인력공단",
        "source_url": "https://www.data.go.kr/data/15003029/openapi.do",
        "raw_path": str(QNET_JSONL.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": retrieved,
        "source_modified_at": None,
        "sha256": digest,
        "rows": len(records),
    }
    upsert_source(connection, source)
    connection.execute("DELETE FROM exam_event WHERE source_id = ?", (QNET_SOURCE_ID,))
    count = 0
    for line, raw in enumerate(records, start=1):
        for event in qnet_events(line, raw):
            connection.execute(INSERT_EVENT, event)
            count += 1
    return len(records), count


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--include-qnet", action="store_true",
                        help="Also import the completed Q-Net JSONL snapshot")
    args = parser.parse_args()
    if not DB.exists():
        parser.error("catalog.sqlite3 is missing; run build_catalog.py first")
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    sources = {source["slug"]: source for source in manifest["datasets"]}
    missing = [slug for slug in STATIC_SLUGS if slug not in sources]
    if missing:
        parser.error(f"Run collect_files.py for: {', '.join(missing)}")

    connection = sqlite3.connect(DB)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        create_schema(connection)
        with connection:
            health = import_static(connection, sources["health_exam_schedule"], health_event)
            data = import_static(connection, sources["data_qualification_schedule"], data_event)
            qnet = import_qnet(connection) if args.include_qnet else None
        counts = connection.execute(
            "SELECT source_id, COUNT(*) FROM exam_event GROUP BY source_id ORDER BY source_id"
        ).fetchall()
        current = connection.execute(
            "SELECT source_id, COUNT(*) FROM exam_event WHERE schedule_year = '2026' "
            "GROUP BY source_id ORDER BY source_id"
        ).fetchall()
        print(json.dumps({
            "static_rows_imported": {"health": health, "data": data},
            "qnet_jsonl_records_and_events": qnet,
            "events_by_source": counts,
            "2026_events_by_source": current,
        }, ensure_ascii=False))
    finally:
        connection.close()


if __name__ == "__main__":
    main()
