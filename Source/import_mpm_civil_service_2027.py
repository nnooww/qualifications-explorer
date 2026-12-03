"""Import the officially announced 2027 national civil service 7/9-grade exams.

These are public recruitment exams, not professional licences. The 7-grade
first written test shares the separately listed PSAT Basic assessment.
Run without flags to inspect the source; ``--import`` writes the catalog.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import fitz

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
SNAPSHOT = ROOT / "raw/mpm_2027_civil_service_plan_20261105.pdf"
DATABASE = ROOT / "catalog.sqlite3"
AUDIT = ROOT / "audit_mpm_civil_service_2027.json"
SOURCE_ID = "mpm-2027-civil-service-plan"
SOURCE_URL = (
    "https://www.mpm.go.kr/mpm/comm/noti/mpmNotice/index.jsp?"
    "boardId=bbs_0000000000000205&cntId=1134&mode=view&pageIdx=1"
)
EXPECTED_SHA256 = "d764a189432f3b0e5f01862db1719047f5c931e30ab5d87573a536933b5a1632"
KST = timezone(timedelta(hours=9))

QUALIFICATIONS = {
    "PUBLIC:civil-service-9": (
        "국가공무원 9급 공개경쟁채용시험", "9급",
        "국가공무원 채용시험입니다. 자격증 발급을 위한 시험이 아닙니다.",
    ),
    "PUBLIC:civil-service-7": (
        "국가공무원 7급 공개경쟁채용시험", "7급",
        "국가공무원 채용시험입니다. 공직적격성평가 기본은 5월 17일~21일 "
        "별도 접수하고, 7급 공채 지원 원서는 7월 12일~16일 접수합니다. "
        "1차에는 공직적격성평가 기본 성적을 활용합니다. 자격증 발급을 "
        "위한 시험이 아닙니다.",
    ),
    "PUBLIC:civil-service-5-admin": (
        "국가공무원 5급 공개경쟁채용시험(행정)", "5급 행정",
        "국가공무원 채용시험입니다. 공직적격성평가 심화는 1월 18일~22일 "
        "별도 접수하고, 5급 공채 원서는 3월 4일~8일 접수합니다. "
        "1차 선발은 공직적격성평가 심화 성적 등으로 대체합니다. 자격증 발급 "
        "시험이 아닙니다.",
    ),
    "PUBLIC:civil-service-5-tech": (
        "국가공무원 5급 공개경쟁채용시험(과학기술)", "5급 과학기술",
        "국가공무원 채용시험입니다. 공직적격성평가 심화는 1월 18일~22일 "
        "별도 접수하고, 5급 공채 원서는 3월 4일~8일 접수합니다. "
        "1차 선발은 공직적격성평가 심화 성적 등으로 대체합니다. 자격증 발급 "
        "시험이 아닙니다.",
    ),
    "PUBLIC:diplomat-candidate": (
        "외교관후보자 선발시험(일반외교)", "일반외교",
        "외교관후보자 채용시험입니다. 공직적격성평가 심화는 1월 18일~22일 "
        "별도 접수하고, 선발시험 원서는 3월 4일~8일 접수합니다. "
        "1차 선발은 공직적격성평가 심화 성적 등으로 대체합니다. 자격증 발급 "
        "시험이 아닙니다.",
    ),
}

# All five rows are transcribed from page 1 of official notice 2026-595.
ROWS = [
    {"id": "PUBLIC:civil-service-9", "stage": "필기", "phase": "written",
     "registration_start": "2027-01-25", "registration_end": "2027-01-29",
     "exam_start": "2027-03-27", "exam_end": "2027-03-27",
     "result_date": "2027-04-30", "raw": "1.25. 09:00 ~ 1.29. 18:00 / 필기 / 3.27. / 4.30."},
    {"id": "PUBLIC:civil-service-9", "stage": "면접", "phase": "practical_or_oral",
     "registration_start": "2027-01-25", "registration_end": "2027-01-29",
     "exam_start": "2027-05-27", "exam_end": "2027-06-01",
     "result_date": "2027-06-16", "raw": "면접 / 5.27.~6.1. / 6.16."},
    {"id": "PUBLIC:civil-service-7", "stage": "공직적격성평가 기본", "phase": "written",
     "registration_start": "2027-05-17", "registration_end": "2027-05-21",
     "exam_start": "2027-07-10", "exam_end": "2027-07-10",
     "result_date": "2027-08-03", "raw": "5.17. 09:00 ~ 5.21. 18:00 / PSAT 기본 별도 접수 / 7.10. / 8.3. / 7급 공채 원서접수 7.12.~7.16."},
    {"id": "PUBLIC:civil-service-7", "stage": "2차 필기", "phase": "written",
     "registration_start": "2027-07-12", "registration_end": "2027-07-16",
     "exam_start": "2027-10-02", "exam_end": "2027-10-02",
     "result_date": "2027-11-09", "raw": "7.12. 09:00 ~ 7.16. 18:00 / 2차 / 10.2. / 11.9."},
    {"id": "PUBLIC:civil-service-7", "stage": "3차 면접", "phase": "practical_or_oral",
     "registration_start": "2027-07-12", "registration_end": "2027-07-16",
     "exam_start": "2027-11-24", "exam_end": "2027-11-27",
     "result_date": "2027-12-09", "raw": "3차 / 11.24.~11.27. / 12.9."},
    {"id": "PUBLIC:civil-service-5-admin", "stage": "공직적격성평가 심화", "phase": "written",
     "registration_start": "2027-01-18", "registration_end": "2027-01-22",
     "exam_start": "2027-02-27", "exam_end": "2027-02-27",
     "result_date": "2027-03-23", "raw": "PSAT 심화 별도 접수 1.18.~1.22. / 2.27. / 3.23.; 5급 공채 원서 3.4.~3.8."},
    {"id": "PUBLIC:civil-service-5-admin", "stage": "2차 필기", "phase": "written",
     "registration_start": "2027-03-04", "registration_end": "2027-03-08",
     "exam_start": "2027-07-13", "exam_end": "2027-07-17",
     "result_date": "2027-09-24", "raw": "5급 행정 공채 원서 3.4.~3.8. / 2차 7.13.~7.17. / 9.24."},
    {"id": "PUBLIC:civil-service-5-admin", "stage": "3차 면접", "phase": "practical_or_oral",
     "registration_start": "2027-03-04", "registration_end": "2027-03-08",
     "exam_start": "2027-10-21", "exam_end": "2027-10-22",
     "result_date": "2027-11-05", "raw": "5급 행정 3차 10.21.~10.22. / 11.5."},
    {"id": "PUBLIC:civil-service-5-tech", "stage": "공직적격성평가 심화", "phase": "written",
     "registration_start": "2027-01-18", "registration_end": "2027-01-22",
     "exam_start": "2027-02-27", "exam_end": "2027-02-27",
     "result_date": "2027-03-23", "raw": "PSAT 심화 별도 접수 1.18.~1.22. / 2.27. / 3.23.; 5급 공채 원서 3.4.~3.8."},
    {"id": "PUBLIC:civil-service-5-tech", "stage": "2차 필기", "phase": "written",
     "registration_start": "2027-03-04", "registration_end": "2027-03-08",
     "exam_start": "2027-07-20", "exam_end": "2027-07-23",
     "result_date": "2027-09-24", "raw": "5급 과학기술 공채 원서 3.4.~3.8. / 2차 7.20.~7.23. / 9.24."},
    {"id": "PUBLIC:civil-service-5-tech", "stage": "3차 면접", "phase": "practical_or_oral",
     "registration_start": "2027-03-04", "registration_end": "2027-03-08",
     "exam_start": "2027-10-23", "exam_end": "2027-10-23",
     "result_date": "2027-11-05", "raw": "5급 과학기술 3차 10.23. / 11.5."},
    {"id": "PUBLIC:diplomat-candidate", "stage": "공직적격성평가 심화", "phase": "written",
     "registration_start": "2027-01-18", "registration_end": "2027-01-22",
     "exam_start": "2027-02-27", "exam_end": "2027-02-27",
     "result_date": "2027-03-23", "raw": "PSAT 심화 별도 접수 1.18.~1.22. / 2.27. / 3.23.; 외교관후보자 원서 3.4.~3.8."},
    {"id": "PUBLIC:diplomat-candidate", "stage": "2차 필기", "phase": "written",
     "registration_start": "2027-03-04", "registration_end": "2027-03-08",
     "exam_start": "2027-07-13", "exam_end": "2027-07-17",
     "result_date": "2027-09-24", "raw": "외교관후보자 원서 3.4.~3.8. / 2차 7.13.~7.17. / 9.24."},
    {"id": "PUBLIC:diplomat-candidate", "stage": "3차 면접", "phase": "practical_or_oral",
     "registration_start": "2027-03-04", "registration_end": "2027-03-08",
     "exam_start": "2027-10-25", "exam_end": "2027-10-25",
     "result_date": "2027-11-05", "raw": "외교관후보자 3차 10.25. / 11.5."},
]


def validated_rows() -> list[dict]:
    raw = SNAPSHOT.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("Official civil-service notice PDF changed")
    with fitz.open(stream=raw, filetype="pdf") as pdf:
        if len(pdf) != 4:
            raise ValueError("Unexpected official notice page count")
        first = pdf[0].get_text().replace(" ", "")
    for marker in (
        "인사혁신처공고제2026-595호", "2027년도국가공무원공개경쟁채용시험등일정공고",
        "5.17.09:00", "7.10.", "10.2.", "11.24.∼11.27.",
        "1.25.09:00", "3.27.", "5.27.∼6.1.", "6.16.",
        "7.20.~7.23.", "7.13.~7.17.", "10.21.~10.22.", "10.23.", "10.25.",
    ):
        if marker not in first:
            raise ValueError(f"Official schedule marker missing: {marker}")
    return ROWS


def build_events(rows: list[dict]) -> list[dict]:
    events = []
    for index, row in enumerate(rows, 1):
        qid = row["id"]
        name = QUALIFICATIONS[qid][0]
        event = empty_event(f"{SOURCE_ID}:{index}", SOURCE_ID, index, name, row)
        event.update(
            source_record_id=f"MPM:2026-595:{index}",
            source_record_url=SOURCE_URL,
            qualification_id=qid,
            qualification_type="공공 채용시험",
            exam_title=(f"2027년 {name} 활용 {row['stage']} (별도 접수)"
                        if row["stage"].startswith("공직적격성평가")
                        else f"2027년 {name} {row['stage']}"),
            exam_kind=row["stage"], round_label="2027년",
            phase=row["phase"], phase_raw=row["stage"],
            schedule_year="2027", schedule_year_basis="official_announcement",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            online_registration_raw=(
                "PSAT 기본 별도 접수 2027-05-17 ~ 2027-05-21, "
                "7급 공채 원서접수 2027-07-12 ~ 2027-07-16"
                if qid == "PUBLIC:civil-service-7" and row["stage"] == "공직적격성평가 기본"
                else "PSAT 심화 별도 접수 2027-01-18 ~ 2027-01-22, "
                     "해당 공채 원서접수 2027-03-04 ~ 2027-03-08"
                if row["stage"] == "공직적격성평가 심화"
                else f"{row['registration_start']} ~ {row['registration_end']}"
            ),
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw=row["raw"], exam_start=row["exam_start"],
            exam_end=row["exam_end"], result_date=row["result_date"],
        )
        events.append(event)
    return events


def import_rows(connection: sqlite3.Connection, rows: list[dict]) -> None:
    for qid, (name, _, _) in QUALIFICATIONS.items():
        existing = connection.execute(
            "SELECT family,name FROM qualification WHERE id=?", (qid,)
        ).fetchone()
        if existing and tuple(existing) != ("public_certification", name):
            raise ValueError(f"Public examination ID conflict: {qid}")
    source = {
        "id": SOURCE_ID,
        "title": "2027년도 국가공무원 공개경쟁채용시험 등 일정 공고",
        "provider": "인사혁신처", "source_url": SOURCE_URL,
        "raw_path": str(SNAPSHOT.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.fromtimestamp(SNAPSHOT.stat().st_mtime, KST).isoformat(timespec="seconds"),
        "source_modified_at": "2026-11-05", "sha256": EXPECTED_SHA256,
        "rows": len(rows),
    }
    with connection:
        upsert_source(connection, source)
        for index, (qid, (name, grade, overview)) in enumerate(QUALIFICATIONS.items(), 1):
            connection.execute(
                """INSERT INTO qualification
                   (id,family,name,grade,managing_body,ministry,status,overview,website,source_id,source_row)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET
                     family=excluded.family,name=excluded.name,grade=excluded.grade,
                     managing_body=excluded.managing_body,ministry=excluded.ministry,
                     status=excluded.status,overview=excluded.overview,
                     website=excluded.website,source_id=excluded.source_id,
                     source_row=excluded.source_row""",
                (qid, "public_certification", name, grade, "인사혁신처", "인사혁신처",
                 "시행중", overview, "https://gongmuwon.gosi.kr/", SOURCE_ID, index),
            )
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, build_events(rows))
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise ValueError(f"Foreign-key violation: {violations[:3]}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    rows = validated_rows()
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            import_rows(connection, rows)
    args.audit_output.write_text(
        json.dumps({"source_url": SOURCE_URL, "source_sha256": EXPECTED_SHA256,
                    "published_on": "2026-11-05", "source_record": "인사혁신처 공고 제2026-595호",
                    "family": "public_certification", "kind": "public_recruitment_not_qualification",
                    "qualification_count": len(QUALIFICATIONS), "events": rows,
                    "imported": args.do_import}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({"imported": args.do_import, "qualifications": len(QUALIFICATIONS),
                      "events": len(rows)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
