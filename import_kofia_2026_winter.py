"""Import three upcoming 2026 KOFIA exams from its official schedule JSON."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
AUDIT = ROOT / "audit_kofia_2026_winter.json"
API_URL = "https://license.kofia.or.kr/examInfo/ajax/examMstInfo.do"
SPECS = (
    ("FCD006", "P:2013-2422", "파생상품투자권유자문인력", "2013-2422",
     39, "2026-12-20", "2026-12-31", "b5b7b5e33020914a861a68287631ae4929b515a757b1d024126dda205dadca85"),
    ("FCF008", "P:2013-2423", "펀드투자권유자문인력", "2013-2423",
     35, "2026-11-29", "2026-12-10", "6c7d15fce26192ea237a038a9babfd04c6a8c375b740420838ab7ecd4ae6650d"),
    ("SCF003", "P:2015-001261", "펀드투자권유대행인", "2015-001261",
     24, "2026-11-29", "2026-12-10", "9e59f7171af441f3403ad08c98edaa335aae19c4ea4386f565a9fc6dafb54b94"),
)


def source_path(code: str) -> Path:
    return ROOT / "raw" / f"kofia_exam_{code}_20261125.json"


def parse_yyyymmdd(value: str) -> str:
    if len(value) < 8 or not value[:8].isdigit():
        raise ValueError(f"Invalid KOFIA date: {value}")
    return date(int(value[:4]), int(value[4:6]), int(value[6:8])).isoformat()


def official_row(spec: tuple) -> tuple[dict, str]:
    code, qid, name, reg_no, expected_round, expected_exam, expected_result, expected_sha256 = spec
    raw = source_path(code).read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != expected_sha256:
        raise ValueError(f"Official KOFIA JSON changed for {code}; review before importing")
    data = json.loads(raw)
    if data.get("examMst", {}).get("koreanLicensenm") != name:
        raise ValueError(f"KOFIA license name changed for {code}")
    candidates = [row for row in data.get("examRcptAllList", [])
                  if row.get("licenseCd") == code
                  and row.get("timeCnt") == expected_round
                  and parse_yyyymmdd(row["examinationDt"]) == expected_exam]
    if len(candidates) != 1:
        raise ValueError(f"Expected one future KOFIA exam for {code}")
    row = candidates[0]
    if (row.get("koreanExamNm") != name or row.get("standardY") != "2026"
            or parse_yyyymmdd(row["successAnnDt"]) != expected_result
            or row.get("examinationPblYn") != "Y"):
        raise ValueError(f"Reviewed KOFIA exam fields changed for {code}")
    return row, digest


def catalog_identity(connection: sqlite3.Connection, spec: tuple) -> dict:
    code, qid, name, reg_no, *_ = spec
    connection.row_factory = sqlite3.Row
    found = connection.execute(
        "SELECT id,name,managing_body,status,registration_number,family "
        "FROM qualification WHERE id=?", (qid,),
    ).fetchone()
    if found is None:
        raise ValueError(f"PQI registration missing: {qid}")
    identity = dict(found)
    if (identity["id"] != qid or identity["name"] != name
            or identity["registration_number"] != reg_no
            or identity["managing_body"] != "한국금융투자협회"
            or identity["status"] != "등록완료" or identity["family"] != "private"):
        raise ValueError(f"PQI identity changed for {code}: {identity}")
    return identity


def build_event(spec: tuple, row: dict) -> dict:
    code, qid, name, reg_no, *_ = spec
    source_id = f"kofia-2026-winter-{code.lower()}"
    event = empty_event(f"{source_id}:{row['examinationCd']}", source_id,
                        1, name, row)
    event.update(
        source_record_id=str(row["examinationCd"]),
        source_record_url=f"https://license.kofia.or.kr/examInfo/examInfo.do?selLicenseCd={code}",
        qualification_id=qid, qualification_type="등록민간자격",
        exam_title=f"제{row['timeCnt']}회 {name}", exam_kind="정기시험",
        round_label=f"제{row['timeCnt']}회", phase="unspecified", phase_raw="시험",
        schedule_year="2026", schedule_year_basis="official_issuer_json",
        registration_start=parse_yyyymmdd(row["receiptSrtDtTm"]),
        registration_end=parse_yyyymmdd(row["receiptEndDtTm"]),
        online_registration_raw=f"{row['receiptSrtDtTm']}~{row['receiptEndDtTm']}",
        online_registration_start=parse_yyyymmdd(row["receiptSrtDtTm"]),
        online_registration_end=parse_yyyymmdd(row["receiptEndDtTm"]),
        exam_date_raw=row["examinationDt"],
        exam_start=parse_yyyymmdd(row["examinationDt"]),
        exam_end=parse_yyyymmdd(row["examinationDt"]),
        exam_start_time=row["examinationTm"].split("-")[0],
        exam_location=row["uExaminationRgnNm"],
        result_date=parse_yyyymmdd(row["successAnnDt"]),
    )
    return event


def import_events(connection: sqlite3.Connection, records: list[tuple]) -> None:
    connection.execute("PRAGMA foreign_keys = ON")
    with connection:
        for spec, row, digest, event in records:
            code, qid, name, reg_no, *_ = spec
            source_id = f"kofia-2026-winter-{code.lower()}"
            source = {
                "id": source_id, "title": f"2026년 {name} 공식 시험일정 JSON",
                "provider": "한국금융투자협회", "source_url": API_URL,
                "raw_path": str(source_path(code).relative_to(ROOT)).replace("\\", "/"),
                "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
                "source_modified_at": None, "sha256": digest, "rows": 1,
            }
            upsert_source(connection, source)
            connection.execute("DELETE FROM exam_event WHERE source_id=?", (source_id,))
            connection.execute(INSERT_EVENT, event)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    records = []
    with sqlite3.connect(args.database, timeout=30) as connection:
        for spec in SPECS:
            row, digest = official_row(spec)
            catalog_identity(connection, spec)
            records.append((spec, row, digest, build_event(spec, row)))
        if args.do_import:
            import_events(connection, records)
    args.audit_output.write_text(json.dumps({
        "api_url": API_URL,
        "records": [{"qualification_id": spec[1], "source_sha256": digest,
                     "source_record_url": event["source_record_url"],
                     "exam_start": event["exam_start"],
                     "registration_start": event["registration_start"],
                     "registration_end": event["registration_end"],
                     "result_date": event["result_date"]}
                    for spec, row, digest, event in records],
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(records)}))


if __name__ == "__main__":
    main()
