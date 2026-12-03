"""Add seven verified public assessments to the three already in the catalog.

This is an as-of-2026-12-03 seed, not a live feed. Dates come only from the
linked official announcements. A published content plan for the 2027 GED
does not give exam dates, so its three qualifications receive no fake event.

Run ``python import_public_exams_20261203.py --database COPY.sqlite3 --import``.
The script never removes records owned by other sources and is safe to rerun.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import fitz
import requests

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DEFAULT_DATABASE = ROOT / "catalog.sqlite3"
RAW = ROOT / "raw"
KIIP_PDF = RAW / "public_kiip_2026_plan.pdf"
KIIP_FINAL_PDF = RAW / "public_kiip_2026_final_evaluation.pdf"
KIIP_CBT_PDF = RAW / "public_kiip_2026_cbt_26.pdf"
GED_PDF = RAW / "public_ged_2027_content_plan.pdf"
EVIDENCE = RAW / "public_exams_20261203_evidence.json"
KIIP_URL = "https://www.kiiptest.org/api/file/download/e9e6de41-3db3-49a1-a962-b4ab725fb30b"
KIIP_FINAL_URL = "https://www.kiiptest.org/api/file/download/516c4aa6-9ca6-4c3e-a365-5c2c8b37be8b"
KIIP_CBT_URL = "https://www.kiiptest.org/api/file/download/dfa2db57-e6e9-4467-a071-edc0d5939f83"
GED_URL = "https://news.cbe.go.kr/upload/cbe/na/bbs_1800/2026/10/34FE0DB3-279B-D4AC-6B35-3450ED849BF3.pdf"
GED_NOTICE_URL = "https://news.cbe.go.kr/cbe/na/ntt/selectNttInfo.do?bbsId=1800&mi=11704&nttSn=1580637"
GED_LIST_URL = "https://news.cbe.go.kr/cbe/na/ntt/selectNttList.do?bbsId=1800&mi=11704"
CSAT_URL = "https://www.moe.go.kr/boardCnts/viewRenew.do?boardID=294&boardSeq=103512&lev=0&m=020402&opType=N"
KIIP_SHA256 = "ec43c6c024b8ce0c57dcf3ba34a3ec7d7cb624b542bb5573e832e437bbc811d4"
KIIP_FINAL_SHA256 = "caa6193342ef26d24844376a0b655847f91b5282826ec69fc09658b9e800f485"
KIIP_CBT_SHA256 = "1873ec88341e28749fd1e15f79a80872bf76334fadc44980b973138f53a10f1d"
GED_SHA256 = "d7d672dec7ef2cc65fe45957ac7fde8d3ebf33629641fa7ecbdf0339e41f833e"
KST = timezone(timedelta(hours=9))
SOURCE_KIIP = "public-2026-kiip-final-rounds"
SOURCE_KIIP_FINAL = "public-2026-kiip-final-evaluation-notice"
SOURCE_KIIP_CBT = "public-2026-kiip-cbt-26"
SOURCE_GED = "public-2027-ged-content-plan"
SOURCE_CSAT = "public-2028-csat-date"


QUALIFICATIONS = (
    # source row, ID, name, grade, managing body, ministry, website, overview
    (SOURCE_KIIP, 1, "PUBLIC:kiip-midterm", "사회통합프로그램 중간평가", "중간평가",
     "법무부", "법무부", "https://www.kiiptest.org/",
     "사회통합프로그램 중간 단계의 기본소양평가입니다. 2026년 제4차 일정은 법무부가 공고했습니다."),
    (SOURCE_KIIP_FINAL, 1, "PUBLIC:kiip-permanent", "사회통합프로그램 영주용 종합평가", "영주용 종합평가",
     "법무부", "법무부", "https://www.kiiptest.org/",
     "영주 신청에 활용되는 사회통합프로그램 종합평가입니다. 2026년 제8차 일정은 법무부가 공고했습니다."),
    (SOURCE_KIIP_FINAL, 2, "PUBLIC:kiip-naturalization", "사회통합프로그램 귀화용 종합평가", "귀화용 종합평가",
     "법무부", "법무부", "https://www.kiiptest.org/",
     "귀화 신청에 활용되는 사회통합프로그램 종합평가입니다. 2026년 제8차 일정은 법무부가 공고했습니다."),
    (SOURCE_GED, 1, "PUBLIC:ged-elementary", "초등학교 졸업학력 검정고시", "초졸",
     "시도교육청", None, GED_LIST_URL,
     "초등학교 졸업학력을 인정받는 검정고시입니다. 2027년 출제 계획은 공고됐으나 시험일과 접수일은 아직 공고되지 않았습니다."),
    (SOURCE_GED, 2, "PUBLIC:ged-middle", "중학교 졸업학력 검정고시", "중졸",
     "시도교육청", None, GED_LIST_URL,
     "중학교 졸업학력을 인정받는 검정고시입니다. 2027년 출제 계획은 공고됐으나 시험일과 접수일은 아직 공고되지 않았습니다."),
    (SOURCE_GED, 3, "PUBLIC:ged-high", "고등학교 졸업학력 검정고시", "고졸",
     "시도교육청", None, GED_LIST_URL,
     "고등학교 졸업학력을 인정받는 검정고시입니다. 2027년 출제 계획은 공고됐으나 시험일과 접수일은 아직 공고되지 않았습니다."),
    (SOURCE_CSAT, 1, "PUBLIC:csat", "대학수학능력시험", "2028학년도",
     "한국교육과정평가원", "교육부", "https://www.suneung.re.kr/",
     "대학 입학을 위한 국가 시험입니다. 교육부가 2028학년도 시험일과 성적 통지일을 발표했으며 원서접수 기간은 아직 공고되지 않았습니다."),
)

EVENT_SPECS = (
    # qualification ID, title, registration start/end, exam, result, source row,
    # source ID, exam locations (None means nationwide or not specified)
    ("PUBLIC:kiip-midterm", "2026년 사회통합프로그램 중간평가 4차",
     "2026-12-07", "2026-12-09", "2026-12-19", "2026-12-28", 1, SOURCE_KIIP, None),
    ("PUBLIC:kiip-permanent", "2026년 사회통합프로그램 영주용 종합평가 8차",
     "2026-11-17", "2026-11-21", "2026-12-05", "2026-12-11", 1, SOURCE_KIIP_FINAL, None),
    ("PUBLIC:kiip-naturalization", "2026년 사회통합프로그램 귀화용 종합평가 8차",
     "2026-11-17", "2026-11-21", "2026-12-05", "2026-12-11", 2, SOURCE_KIIP_FINAL, None),
    ("PUBLIC:csat", "2028학년도 대학수학능력시험",
     None, None, "2027-11-18", "2027-12-10", 1, SOURCE_CSAT, None),
    # The official 26th CBT timetable specifies the assessment type and site
    # for each date. The official guide permits CBT for naturalization, while
    # permanent-residency comprehensive assessment is PBT only.
    ("PUBLIC:kiip-midterm", "2026년 사회통합프로그램 중간평가 CBT 26기",
     "2026-12-03", "2026-12-09", "2026-12-14", "2026-12-16", 1, SOURCE_KIIP_CBT, "서울, 대전, 광명"),
    ("PUBLIC:kiip-midterm", "2026년 사회통합프로그램 중간평가 CBT 26기",
     "2026-12-03", "2026-12-09", "2026-12-18", "2026-12-22", 2, SOURCE_KIIP_CBT, "서울, 대전, 광명"),
    ("PUBLIC:kiip-midterm", "2026년 사회통합프로그램 중간평가 CBT 26기",
     "2026-12-03", "2026-12-09", "2026-12-21", "2026-12-23", 3, SOURCE_KIIP_CBT, "서울, 대전, 광명"),
    ("PUBLIC:kiip-naturalization", "2026년 사회통합프로그램 귀화용 종합평가 CBT 26기",
     "2026-12-03", "2026-12-09", "2026-12-17", "2026-12-21", 4, SOURCE_KIIP_CBT, "서울, 광명"),
    ("PUBLIC:kiip-naturalization", "2026년 사회통합프로그램 귀화용 종합평가 CBT 26기",
     "2026-12-03", "2026-12-09", "2026-12-24", "2026-12-29", 5, SOURCE_KIIP_CBT, "서울, 광명"),
)


def verified_evidence() -> dict:
    """Capture the exact official claims used when an HTML copy is unavailable."""
    return {
        "verified_as_of": "2026-12-03",
        "ged": {
            "source_url": GED_URL,
            "notice_url": GED_NOTICE_URL,
            "publisher": "충청북도교육청",
            "notice": "2027년 초졸·중졸·고졸 검정고시 출제 계획 안내",
            "notice_date": "2026-10-12",
            "schedule_state": "2027년 시행일·접수일·발표일 공고 없음",
            "method": "공식 검정고시 공고 목록 확인; 출제 계획과 시행 계획을 구분",
        },
        "csat": {
            "source_url": CSAT_URL,
            "publisher": "교육부",
            "notice": "2028학년도 대학수학능력시험은 2027년 11월 18일(목)에 시행됩니다",
            "notice_date": "2025-06-01",
            "exam_date": "2027-11-18",
            "result_date": "2027-12-10",
            "registration_state": "공고에 원서접수 기간 미기재",
            "method": "교육부 공식 보도자료 본문 확인",
        },
    }


def _pinned_pdf(path: Path, url: str, expected_hash: str) -> bytes:
    if not path.exists():
        response = requests.get(url, timeout=25)
        response.raise_for_status()
        if not response.content.startswith(b"%PDF-"):
            raise ValueError(f"Official source did not return a PDF: {url}")
        path.write_bytes(response.content)
    pdf_bytes = path.read_bytes()
    if hashlib.sha256(pdf_bytes).hexdigest() != expected_hash:
        raise ValueError(f"Pinned PDF changed; review source: {url}")
    return pdf_bytes


def load_evidence() -> tuple[str, str, str]:
    RAW.mkdir(exist_ok=True)
    pdf_bytes = _pinned_pdf(KIIP_PDF, KIIP_URL, KIIP_SHA256)
    final_bytes = _pinned_pdf(KIIP_FINAL_PDF, KIIP_FINAL_URL, KIIP_FINAL_SHA256)
    cbt_bytes = _pinned_pdf(KIIP_CBT_PDF, KIIP_CBT_URL, KIIP_CBT_SHA256)
    ged_bytes = _pinned_pdf(GED_PDF, GED_URL, GED_SHA256)
    with fitz.open(stream=pdf_bytes, filetype="pdf") as document:
        page = document[0].get_text()
    if not all(part in page for part in (
        "2026년 사회통합프로그램", "중간평가(4차)", "종합평가(8차)",
        "12.19.", "12.28", "12.5.", "12.11.",
    )):
        raise ValueError("Pinned KIIP PDF does not contain expected final rounds")
    with fitz.open(stream=final_bytes, filetype="pdf") as document:
        final_notice = document[0].get_text()
    if not all(part in final_notice for part in (
        "영주용", "귀화용", "12월 5일", "11. 17.", "11. 21.", "12. 11.",
    )):
        raise ValueError("Pinned final evaluation notice does not confirm both tracks")
    with fitz.open(stream=cbt_bytes, filetype="pdf") as document:
        cbt_text = "\n".join(page.get_text() for page in document[:2])
    if not all(part in cbt_text for part in (
        "중간평가", "종합평가", "12.14.", "12.17.", "12.18.",
        "12.21.", "12.24.", "12.29.",
    )):
        raise ValueError("Pinned 26th CBT timetable is incomplete")
    with fitz.open(stream=ged_bytes, filetype="pdf") as document:
        ged_text = "\n".join(page.get_text() for page in document)
    if not all(part in ged_text for part in (
        "2027년 초졸", "출제 계획", "초졸", "중졸", "고졸",
    )):
        raise ValueError("Pinned GED source is not the 2027 content plan")
    payload = json.dumps(verified_evidence(), ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    if not EVIDENCE.exists() or EVIDENCE.read_text(encoding="utf-8") != payload:
        EVIDENCE.write_text(payload, encoding="utf-8")
    return KIIP_SHA256, KIIP_FINAL_SHA256, hashlib.sha256(payload.encode("utf-8")).hexdigest()


def sources(pdf_hash: str, final_hash: str, evidence_hash: str) -> list[dict]:
    retrieved = datetime.now(KST).isoformat(timespec="seconds")
    return [
        {"id": SOURCE_KIIP, "title": "2026년 사회통합프로그램 기본소양평가 일정",
         "provider": "법무부 이민통합과", "source_url": KIIP_URL,
         "raw_path": "raw/public_kiip_2026_plan.pdf", "retrieved_at_kst": retrieved,
         "source_modified_at": "2025-12", "sha256": pdf_hash, "rows": 1},
        {"id": SOURCE_KIIP_FINAL, "title": "2026년 사회통합프로그램 제8차 종합평가 접수 안내",
         "provider": "한국이민재단", "source_url": KIIP_FINAL_URL,
         "raw_path": "raw/public_kiip_2026_final_evaluation.pdf", "retrieved_at_kst": retrieved,
         "source_modified_at": "2026-11-13", "sha256": final_hash, "rows": 2},
        {"id": SOURCE_KIIP_CBT, "title": "2026년 사회통합프로그램 CBT 26기 일정",
         "provider": "한국이민재단", "source_url": KIIP_CBT_URL,
         "raw_path": "raw/public_kiip_2026_cbt_26.pdf", "retrieved_at_kst": retrieved,
         "source_modified_at": "2026-11-30", "sha256": KIIP_CBT_SHA256, "rows": 5},
        {"id": SOURCE_GED, "title": "2027년 초졸·중졸·고졸 검정고시 출제 계획 안내",
         "provider": "충청북도교육청", "source_url": GED_URL,
         "raw_path": "raw/public_ged_2027_content_plan.pdf", "retrieved_at_kst": retrieved,
         "source_modified_at": "2026-10-12", "sha256": GED_SHA256, "rows": 3},
        {"id": SOURCE_CSAT, "title": "2028학년도 대학수학능력시험 시행일 발표",
         "provider": "교육부", "source_url": CSAT_URL,
         "raw_path": "raw/public_exams_20261203_evidence.json", "retrieved_at_kst": retrieved,
         "source_modified_at": "2025-06-01", "sha256": evidence_hash, "rows": 1},
    ]


def events() -> list[dict]:
    by_id = {row[2]: row for row in QUALIFICATIONS}
    result = []
    for (identifier, title, registration_start, registration_end, exam_day,
         result_day, source_row, source_id, locations) in EVENT_SPECS:
        source_url = (CSAT_URL if source_id == SOURCE_CSAT else
                      KIIP_CBT_URL if source_id == SOURCE_KIIP_CBT else
                      KIIP_FINAL_URL if source_id == SOURCE_KIIP_FINAL else KIIP_URL)
        raw = {
            "official_source": source_url,
            "annual_plan_source": KIIP_URL if source_id == SOURCE_KIIP_FINAL else None,
            "as_of": "2026-12-03", "registration_start": registration_start,
            "registration_end": registration_end, "exam_date": exam_day,
            "result_date": result_day,
            "locations": locations,
            "registration_note": "교육부 시행일 발표에는 원서접수 기간 없음" if identifier == "PUBLIC:csat" else None,
        }
        event = empty_event(f"{source_id}:{identifier}:{exam_day}", source_id,
                            source_row, by_id[identifier][3], raw)
        event.update(
            source_record_id=f"{source_id}:{source_row}:{exam_day}",
            source_record_url=source_url,
            qualification_id=identifier, qualification_type="공공 능력시험",
            exam_title=title, exam_kind=by_id[identifier][4],
            round_label=("2028학년도" if identifier == "PUBLIC:csat" else
                         "CBT 26기" if source_id == SOURCE_KIIP_CBT else
                         "제4차" if identifier == "PUBLIC:kiip-midterm" else "제8차"),
            phase="unspecified", phase_raw=("시험" if identifier == "PUBLIC:csat" else
                                            "CBT" if source_id == SOURCE_KIIP_CBT else "PBT"),
            schedule_year=exam_day[:4], schedule_year_basis="official_announcement",
            registration_start=registration_start, registration_end=registration_end,
            exam_date_raw=exam_day, exam_start=exam_day, exam_end=exam_day,
            exam_location=locations, result_date=result_day,
        )
        result.append(event)
    return result


def import_into(connection: sqlite3.Connection, pdf_hash: str, final_hash: str,
                evidence_hash: str) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    expected = {row[2]: row[3] for row in QUALIFICATIONS}
    for identifier, name in expected.items():
        existing = connection.execute(
            "SELECT family,name FROM qualification WHERE id=?", (identifier,)
        ).fetchone()
        if existing and tuple(existing) != ("public_certification", name):
            raise ValueError(f"Qualification ID belongs to another record: {identifier}")
    with connection:
        for source in sources(pdf_hash, final_hash, evidence_hash):
            upsert_source(connection, source)
        for source_id, source_row, identifier, name, grade, body, ministry, website, overview in QUALIFICATIONS:
            connection.execute(
                """INSERT INTO qualification
                   (id,family,name,grade,managing_body,ministry,status,overview,website,source_id,source_row)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET
                     family=excluded.family, name=excluded.name, grade=excluded.grade,
                     managing_body=excluded.managing_body, ministry=excluded.ministry,
                     status=excluded.status, overview=excluded.overview,
                     website=excluded.website, source_id=excluded.source_id,
                     source_row=excluded.source_row""",
                (identifier, "public_certification", name, grade, body, ministry,
                 "시행중", overview, website, source_id, source_row),
            )
            if source_id == SOURCE_GED:
                connection.execute(
                    """INSERT INTO qualification_detail (qualification_id,label,content,source_row)
                       VALUES (?,?,?,?) ON CONFLICT(qualification_id,source_row)
                       DO UPDATE SET label=excluded.label, content=excluded.content""",
                    (identifier, "일정 공개 상태",
                     "2027년 시행일·접수일·발표일 공식 공고 없음 (2026-12-03 확인).", 1),
                )
        connection.execute(
            "DELETE FROM exam_event WHERE source_id IN (?,?,?,?)",
            (SOURCE_KIIP, SOURCE_KIIP_FINAL, SOURCE_KIIP_CBT, SOURCE_CSAT)
        )
        connection.executemany(INSERT_EVENT, events())
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise ValueError(f"Broken foreign keys: {violations[:3]}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DEFAULT_DATABASE)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    pdf_hash, final_hash, evidence_hash = load_evidence()
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            import_into(connection, pdf_hash, final_hash, evidence_hash)
    print(json.dumps({"imported": args.do_import, "qualifications": len(QUALIFICATIONS),
                      "events": len(EVENT_SPECS), "unannounced_exam_dates": 3}, ensure_ascii=False))


if __name__ == "__main__":
    main()
