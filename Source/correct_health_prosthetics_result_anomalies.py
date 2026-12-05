"""Correct seven scoped historical result dates without changing raw records.

Four source rows show a result before the exam. Three are written-stage planned
dates misplaced on practical rows, while the 2007 row remains unresolved.
Kuksiwon's final-result notices establish the exact final dates for rounds
22-24. The same notices supersede two general-row planned result dates.
Only result_date changes. Run without --import to inspect the proposal.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sqlite3
from datetime import datetime, timezone, timedelta
from pathlib import Path


ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "raw" / "health_exam_schedule.csv"
SOURCE_SHA256 = "26d6f31ca3aec42807af0e459be55ab764e6cd7d31ca82735cd45b765df65e6b"
AUDIT = ROOT / "audit_health_prosthetics_result_fix_20261206.json"
EVIDENCE_DIR = ROOT / "raw" / "health_prosthetics_result_recheck_20261206"

# Source row is the one-based CSV line, including the header. Last two fields
# are the source's planned result and the official actual result, respectively.
ROWS = (
    ("15061941:174", 174, "2007", "7", "의지·보조기기사", "unspecified", "2007-03-17", "2007-03-03", None),
    ("15061941:678", 678, "2021", "22", "의지·보조기기사", "unspecified", "2021-11-27", "2022-02-16", "2022-02-15"),
    ("15061941:692", 692, "2021", "22", "의지·보조기기사(실기)", "practical", "2022-02-05", "2021-12-16", "2022-02-15"),
    ("15061941:722", 722, "2022", "23", "의지·보조기기사", "unspecified", "2022-11-26", "2023-02-22", "2023-02-21"),
    ("15061941:735", 735, "2022", "23", "의지·보조기기사(실기)", "practical", "2023-02-11", "2022-12-15", "2023-02-21"),
    ("15061941:760", 760, "2023", "24", "의지·보조기기사", "unspecified", "2023-11-25", "2024-02-27", "2024-02-27"),
    ("15061941:773", 773, "2023", "24", "의지·보조기기사(실기)", "practical", "2024-02-17", "2023-12-14", "2024-02-27"),
)

OFFICIAL_FILES = {
    "kuksiwon_2021_written_result.html": ("2c9ad1fd9131bcb0f02221811e60a3a3e0b29c80312d0fe62fcec395b352cc70", "https://www.kuksiwon.or.kr/news/brd/m_54/view.do?seq=451"),
    "kuksiwon_2022_written_result.html": ("f3c92429f00bd34e36df4372f506919670e5d9224de701a5b59284f3f6310def", "https://www.kuksiwon.or.kr/news/brd/m_54/view.do?seq=490"),
    "kuksiwon_2021_final_result.html": ("47d45fdf33a533c2452051f9e3c77ce101a797dc9abcb12b4e4bad8cb7bf8f02", "https://www.kuksiwon.or.kr/news/brd/m_54/view.do?seq=464"),
    "kuksiwon_2022_final_result.html": ("062fd46e06db728068ee7a0ea01234b4f3e1c45f36c7fb02fa8b2ec874bba31b", "https://www.kuksiwon.or.kr/news/brd/m_54/view.do?seq=507"),
    "kuksiwon_2023_written_result.html": ("de5b3000cb9c252298121224f6869e10bd57a2d34213a7d4a908caa87d605f62", "https://www.kuksiwon.or.kr/news/brd/m_54/view.do?seq=545"),
    "kuksiwon_2023_final_result.html": ("94360884848c6046dc1516e5ff0f95d2e796776435692db193a3938252398b8e", "https://www.kuksiwon.or.kr/news/brd/m_54/view.do?seq=561"),
    "kuksiwon_past_results.html": ("fcfdf2f8a59bdfb4e7a089e94256d7458b20f2e36bc609a74b59370154c79b94", "https://www.kuksiwon.or.kr/peryearPass/list.do?seq=13&srchWord=27"),
}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_evidence() -> list[dict[str, str]]:
    if sha256(SOURCE) != SOURCE_SHA256:
        raise ValueError("Kuksiwon source CSV hash changed")
    records = []
    for name, (expected_hash, url) in OFFICIAL_FILES.items():
        path = EVIDENCE_DIR / name
        if sha256(path) != expected_hash:
            raise ValueError(f"official evidence hash changed: {name}")
        records.append({"url": url, "path": str(path.relative_to(ROOT)).replace("\\", "/"), "sha256": expected_hash})
    return records


def source_rows() -> dict[int, dict[str, str]]:
    with SOURCE.open(encoding="cp949", newline="") as handle:
        return dict(enumerate(csv.DictReader(handle), start=2))


def inspect(conn: sqlite3.Connection) -> list[dict[str, object]]:
    raw_rows = source_rows()
    out = []
    for event_id, line, year, round_label, name, phase, exam, source_result, actual_result in ROWS:
        source = raw_rows[line]
        expected = {"연도": year, "회차": round_label, "직종": name, "시험일": exam, "합격자발표예정일": source_result}
        if any(source[key] != value for key, value in expected.items()):
            raise ValueError(f"source CSV identity changed: {event_id}")
        row = conn.execute("SELECT * FROM exam_event WHERE id = ?", (event_id,)).fetchone()
        if row is None:
            raise ValueError(f"event missing: {event_id}")
        fields = dict(row)
        if any((fields[k] != v for k, v in {
            "source_id": "15061941", "source_row": line,
            "source_record_id": f"{year}:{round_label}:{name}",
            "qualification_name": name, "round_label": round_label,
            "phase": phase, "exam_start": exam,
            "exam_title": source["시험명"],
        }.items())):
            raise ValueError(f"database event identity changed: {event_id}")
        payload = json.loads(fields["raw_payload_json"])
        if any(payload[k] != v for k, v in expected.items()):
            raise ValueError(f"database raw payload changed: {event_id}")
        if fields["result_date"] not in (source_result, actual_result):
            raise ValueError(f"result_date independently corrected; review before running: {event_id}")
        if fields["result_date_end"] is not None:
            raise ValueError(f"unexpected result_date_end: {event_id}")
        out.append({
            "event_id": event_id, "source_row": line, "qualification_name": name,
            "phase": phase, "exam_start": exam,
            "source_planned_result": source_result,
            "current_result_date": fields["result_date"],
            "verified_actual_result": actual_result,
            "action": "correct" if fields["result_date"] != actual_result else "already_correct",
        })
    return out


def apply(conn: sqlite3.Connection, *, do_import: bool = False) -> list[dict[str, object]]:
    if do_import:
        conn.execute("BEGIN IMMEDIATE")
    try:
        rows = inspect(conn)
        if do_import:
            for row in rows:
                if row["action"] == "correct":
                    cur = conn.execute(
                        "UPDATE exam_event SET result_date = ? WHERE id = ? AND result_date = ?",
                        (row["verified_actual_result"], row["event_id"], row["source_planned_result"]),
                    )
                    if cur.rowcount != 1:
                        raise ValueError(f"concurrent change: {row['event_id']}")
            conn.commit()
    except Exception:
        if do_import:
            conn.rollback()
        raise
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true", help="correct only the six verified inconsistent result_date values")
    args = parser.parse_args()
    evidence = verify_evidence()
    with sqlite3.connect(args.db) as conn:
        conn.row_factory = sqlite3.Row
        rows = apply(conn, do_import=args.do_import)
    audit = {
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_url": "https://www.data.go.kr/data/15061941/fileData.do",
        "source_path": "raw/health_exam_schedule.csv",
        "source_sha256": SOURCE_SHA256,
        "official_evidence": evidence,
        "interpretation": {
            "15061941:174": "2007 제7회 단계별 발표일을 공식 공고로 확인하지 못함. 시험 이후 발표일을 추정하지 않음.",
            "15061941:678": "제22회 일반 행의 2022-02-16은 최종 발표 예정일. 국시원 제22회 최종 합격 실제 발표는 2022-02-15.",
            "15061941:692": "제22회 실기 행의 2021-12-16은 필기 합격 발표일. 2022-02-05 실기를 포함한 같은 회차 최종 합격은 2022-02-15 실제 발표.",
            "15061941:722": "제23회 일반 행의 2023-02-22는 최종 발표 예정일. 국시원 제23회 최종 합격 실제 발표는 2023-02-21.",
            "15061941:735": "제23회 실기 행의 2022-12-15는 필기 발표 예정일(실제 2022-12-14). 2023-02-11 실기를 포함한 같은 회차 최종 합격은 2023-02-21 실제 발표.",
            "15061941:760": "제24회 일반 행의 2024-02-27 예정일은 국시원 실제 최종 발표일과 일치해 변경하지 않음.",
            "15061941:773": "제24회 실기 행의 2023-12-14는 필기 발표 예정일(실제 2023-12-13). 2024-02-17 실기를 포함한 같은 회차 최종 합격은 2024-02-27 실제 발표.",
        },
        "official_source_caveat": "2023년 필기 보도자료의 본문 후반 한 문장에는 '제23회' 오기가 있지만 제목과 첫 문장은 제24회이며, 제24회 최종 합격 보도자료가 실기 2024-02-17과 발표 2024-02-27을 직접 확인한다.",
        "decision": "제7회는 역전된 표시 날짜만 NULL, 제22~24회 실기 행은 각 회차의 공식 실제 최종 합격 발표일로 교정. 제22~23회 일반 행의 예정일도 실제일로 교정하고 제24회 일반 행은 일치 확인만 수행. 원본 예정일은 raw_payload_json과 CSV에 보존.",
        "database_written": args.do_import and any(row["action"] == "correct" for row in rows),
        "updated_count": sum(row["action"] == "correct" for row in rows) if args.do_import else 0,
        "proposed_count": sum(row["action"] == "correct" for row in rows),
        "rows": rows,
    }
    args.audit.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"database_written": audit["database_written"], "updated_count": audit["updated_count"], "proposed_count": audit["proposed_count"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
