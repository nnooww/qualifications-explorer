"""Import the 2027 non-Q-Net national-technical plan from the official MOEL PDF.

The pinned 81-page PDF has separate issuer plans on pages 34, 40, 45, 51,
60-63, 66, 70, and 74. This importer transcribes only explicitly published
dates or exam windows and matches each qualification to the exact catalog name
and the issuer confirmed by the official 2026 plan. It excludes local rolling
sessions, school-only written exemptions, and qualifications with no 2027 exam.

    python build_2027_non_qnet_events.py           # audit only
    python build_2027_non_qnet_events.py --import  # replace this source's rows
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from collections import Counter
from datetime import date
from pathlib import Path

import fitz

from build_2027_pdf_events import DB, PDF, ROOT, SOURCE_PAGE, source_document
from build_exam_events import INSERT_EVENT, empty_event, upsert_source


SOURCE_ID = "moel-2027-non-qnet-plan"
AUDIT = ROOT / "audit_2027_non_qnet_events.json"
INSTITUTIONS = ROOT / "moel_2026_institutions.json"
DATE_PAGES = (34, 40, 45, 51, 60, 62, 63, 66, 70, 74)

KORCHAM = "대한상공회의소"
KINS = "한국원자력안전기술원"
KOFIC = "영화진흥위원회"
KOCCA = "한국콘텐츠진흥원"
KCA = "한국방송통신전파진흥원"
KOMIR = "한국광해광업공단"
KDATA = "한국데이터산업진흥원"
KIDP = "한국디자인진흥원"


def day(raw: str) -> str:
    month, number = raw.split(".")
    return date(2027, int(month), int(number)).isoformat()


def window(raw: str | tuple[str, str]) -> tuple[str, str]:
    if isinstance(raw, str):
        return day(raw), day(raw)
    first, last = map(day, raw)
    if last < first:
        raise ValueError(f"Reversed 2027 date window: {raw}")
    return first, last


def entries() -> list[dict]:
    rows: list[dict] = []

    def add(body: str, name: str, round_no: int, phase: str, page: int,
            registration: str | tuple[str, str], exam: str | tuple[str, str],
            result: str | None, *, kind: str = "정기검정", note: str = "") -> None:
        registration_start, registration_end = window(registration)
        exam_start, exam_end = window(exam)
        if registration_end > exam_end:
            raise ValueError(f"Registration ends after exam: {name}")
        result_date = day(result) if result else None
        if result_date and result_date < exam_end:
            raise ValueError(f"Result precedes exam: {name}")
        rows.append({
            "institution": body, "name": name, "round": round_no,
            "phase": phase, "page": page, "kind": kind,
            "registration_start": registration_start,
            "registration_end": registration_end,
            "exam_start": exam_start, "exam_end": exam_end,
            "result_date": result_date, "note": note,
        })

    # 대한상공회의소, p.34. Other grades use local rolling sessions (p.35).
    for grade in (1, 2, 3):
        name = f"한글속기{grade}급"
        add(KORCHAM, name, 1, "practical", 34, ("3.4", "3.10"), "3.27", "4.27")
        add(KORCHAM, name, 2, "practical", 34, ("8.12", "8.18"), "9.4", "10.5")
    for name in ("전자상거래관리사2급", "전자상거래운용사"):
        add(KORCHAM, name, 1, "written", 34, ("5.20", "5.26"), "6.12", "7.1")
        add(KORCHAM, name, 1, "practical", 34, ("9.30", "10.6"), "10.23", "11.23")

    # 한국원자력안전기술원, p.40.
    for name in ("방사선관리기술사", "원자력발전기술사"):
        add(KINS, name, 1, "written", 40, ("3.15", "3.19"), "4.18", "6.18")
        add(KINS, name, 1, "practical_or_oral", 40,
            ("6.21", "6.25"), "7.15", "7.30", note="면접시험")
    add(KINS, "원자력기사", 1, "written", 40, ("8.2", "8.6"), "9.5", "10.15")
    add(KINS, "원자력기사", 1, "practical", 40,
        ("10.18", "10.22"), "11.14", "12.24")

    # 영화진흥위원회, p.45.
    add(KOFIC, "영사산업기사", 1, "written", 45,
        ("8.16", "8.20"), "9.25", "10.18")
    add(KOFIC, "영사산업기사", 1, "practical", 45,
        ("10.18", "10.22"), "11.20", "11.29")
    add(KOFIC, "영사기능사", 1, "written", 45,
        ("2.10", "2.19"), "3.20", "4.12")
    add(KOFIC, "영사기능사", 1, "practical", 45,
        ("4.12", "4.16"), ("5.14", "5.21"), "6.14")

    # 한국콘텐츠진흥원, p.51.
    for name in ("게임기획전문가", "게임그래픽전문가", "게임프로그래밍전문가"):
        add(KOCCA, name, 1, "written", 51, ("3.31", "4.9"), "5.29", "6.22")
        add(KOCCA, name, 1, "practical", 51,
            ("7.28", "8.6"), "9.11", "10.26")

    # 한국방송통신전파진흥원, pp.60, 62. CBT written dates are published
    # windows; the issuer says the individual dates are announced separately.
    for (round_no, written_reg, written_exam, written_result, practical_reg,
         standard_exam, standard_result, spectrum_exam, spectrum_result) in (
        (1, ("1.25", "1.28"), ("2.10", "3.5"), "3.12",
         ("3.15", "3.18"), ("4.10", "4.25"), "5.7",
         ("3.27", "3.28"), "4.9"),
        (2, ("5.10", "5.14"), ("5.24", "6.14"), "6.18",
         ("6.21", "6.24"), ("7.24", "8.6"), "8.27",
         ("7.3", "7.4"), "7.16"),
        (4, ("8.30", "9.2"), ("9.13", "10.8"), "10.15",
         ("10.18", "10.21"), ("11.13", "11.28"), "12.10",
         ("10.30", "10.31"), "11.12"),
    ):
        rounds = {
            "통신설비기능장": (1, 4),
            "정보보안기사": (1, 2, 4),
            "정보보안산업기사": (1, 2, 4),
            "정보통신기사": (1, 2, 4),
            "정보통신산업기사": (1, 2, 4),
            "정보통신기능사": (1, 2, 4),
            "무선설비기사": (1, 2, 4),
            "무선설비산업기사": (1, 2, 4),
            "무선설비기능사": (1, 4),
            "방송통신기사": (1, 4),
            "방송통신산업기사": (1, 4),
            "방송통신기능사": (1,),
            "전파전자통신기사": (1, 4),
            "전파전자통신산업기사": (1,),
            "전파전자통신기능사": (1, 2, 4),
        }
        for name, allowed_rounds in rounds.items():
            if round_no not in allowed_rounds:
                continue
            spectrum = name.startswith("전파전자통신") and (
                round_no in (1, 4) or name == "전파전자통신기능사")
            practical_exam = spectrum_exam if spectrum else standard_exam
            practical_result = spectrum_result if spectrum else standard_result
            add(KCA, name, round_no, "written", 60,
                written_reg, written_exam, written_result,
                note="CBT 시행기간, 개별 시험일은 시행기관 별도 공지")
            add(KCA, name, round_no, "practical", 60,
                practical_reg, practical_exam, practical_result,
                note="종목별 시행회차 근거: PDF 62쪽")

    # KCA technologist has separate written/oral dates on p.60.
    add(KCA, "정보통신기술사", 1, "written", 60,
        ("1.11", "1.14"), "1.30", "3.5")
    add(KCA, "정보통신기술사", 1, "practical_or_oral", 60,
        ("3.8", "3.11"), ("4.3", "4.4"), "4.9", note="면접시험")
    add(KCA, "정보통신기술사", 2, "written", 60,
        ("6.28", "7.1"), "8.7", "9.3")
    add(KCA, "정보통신기술사", 2, "practical_or_oral", 60,
        ("9.6", "9.9"), ("10.16", "10.17"), "10.22", note="면접시험")

    # Separate publicly announced urgent sitting for this one qualification.
    add(KCA, "전파전자통신기능사", 1, "written", 63,
        ("8.2", "8.4"), "8.13", "8.20", kind="수시검정")
    add(KCA, "전파전자통신기능사", 1, "practical", 63,
        ("8.23", "8.24"), ("9.4", "9.5"), "9.10", kind="수시검정")

    # 한국광해광업공단, p.66. These are literal rows from the issuer table.
    komir_rows = (
        ("자원관리기술사", 1, ("7.19", "7.23"), "9.4", "9.29", ("10.12", "10.15"), "11.6", "11.24"),
        ("광해방지기술사", 1, ("3.15", "3.19"), "4.17", "5.19", ("5.31", "6.3"), "6.26", "7.14"),
        ("광해방지기사", 1, ("2.22", "2.26"), "4.3", "4.28", ("5.6", "5.11"), "6.12", "6.30"),
        ("광산보안기사", 1, ("2.1", "2.5"), "3.20", "4.7", ("4.13", "4.16"), ("5.15", "5.30"), "6.16"),
        ("광산보안산업기사", 1, ("2.1", "2.5"), "3.20", "4.7", ("4.13", "4.16"), ("5.15", "5.30"), "6.16"),
        ("광산보안기능사", 1, ("1.18", "1.22"), "3.6", "3.24", ("3.29", "4.1"), ("5.2", "5.16"), "5.26"),
        ("광산보안기능사", 2, ("6.21", "6.25"), "7.31", "8.18", ("8.23", "8.26"), ("9.18", "10.3"), "10.20"),
        ("시추기능사", 1, ("6.28", "7.2"), "8.21", "9.8", ("9.20", "9.23"), ("10.9", "10.24"), "11.3"),
    )
    for name, round_no, wr, we, wp, pr, pe, pp in komir_rows:
        add(KOMIR, name, round_no, "written", 66, wr, we, wp)
        add(KOMIR, name, round_no, "practical", 66, pr, pe, pp)

    # 한국데이터산업진흥원, p.70. The printed final-result years are '26
    # although the plan and both exams are explicitly 2027; omit those fields.
    for round_no, wr, we, wp, pr, pe in (
        (14, ("3.8", "3.12"), "4.10", "4.30", ("5.24", "5.28"), "6.26"),
        (15, ("8.2", "8.6"), "9.4", "9.24", ("10.25", "10.29"), "11.27"),
    ):
        add(KDATA, "빅데이터분석기사", round_no, "written", 70, wr, we, wp)
        add(KDATA, "빅데이터분석기사", round_no, "practical", 70,
            pr, pe, None, note="최종합격 발표 연도는 원문에 '26으로 인쇄되어 확인 필요")

    # 한국디자인진흥원, p.74.
    add(KIDP, "서비스·경험디자인기사", 8, "written", 74,
        ("2.22", "2.26"), "3.20", "4.23")
    add(KIDP, "서비스·경험디자인기사", 8, "practical", 74,
        ("4.26", "4.30"), "6.5", "7.16")
    return rows


def validate_pdf(document: fitz.Document) -> None:
    if len(document) != 81:
        raise ValueError("Expected the reviewed 81-page official PDF")
    anchors = {
        34: ("한글속기", "전자상거래", "03.27", "10.23"),
        40: ("방사선관리기술사", "원자력기사", "4.18", "11.14"),
        45: ("영사산업기사", "영사기능사", "9.25", "3.20"),
        51: ("게임기획전문가", "게임프로그래밍전문가", "5.29", "9.11"),
        60: ("기술사", "기능장", "2.10", "11.28"),
        62: ("정보통신기술사", "전파전자", "방송통신"),
        63: ("전파전자통신기능사", "8.13", "9.4"),
        66: ("자원관리", "시추", "7.31", "10.9"),
        70: ("제14회", "제15회", "’27.4.10", "’27.11.27"),
        74: ("제8회", "3.20", "6.5"),
    }
    for page, phrases in anchors.items():
        text = document[page - 1].get_text()
        if not all(phrase in text for phrase in phrases):
            raise ValueError(f"Reviewed issuer schedule differs on PDF page {page}")


def build_events(connection: sqlite3.Connection, source: dict) -> tuple[list[dict], dict]:
    mapping = json.loads(INSTITUTIONS.read_text(encoding="utf-8"))["by_id"]
    catalog = {row[0]: row[1] for row in connection.execute(
        "SELECT id, name FROM qualification WHERE family='national_technical'")}
    by_identity = {}
    for identifier, evidence in mapping.items():
        if identifier in catalog and catalog[identifier] == evidence["name"]:
            by_identity.setdefault((evidence["institution"], evidence["name"]), []).append(identifier)

    records = entries()
    events = []
    for index, item in enumerate(records, start=1):
        matches = by_identity.get((item["institution"], item["name"]), [])
        if len(matches) != 1:
            raise ValueError(f"No unique verified issuer/name catalog row: {item}")
        identifier = matches[0]
        phase_label = {"written": "필기", "practical": "실기",
                       "practical_or_oral": "면접"}[item["phase"]]
        raw = {**item, "pdf_sha256": source["sha256"],
               "official_notice": SOURCE_PAGE}
        event = empty_event(f"{SOURCE_ID}:{index}", SOURCE_ID, index, item["name"], raw)
        event.update(
            source_record_id=(f"p{item['page']}:{item['institution']}:{item['name']}:"
                              f"{item['kind']}:{item['round']}:{item['phase']}"),
            source_record_url=f"{source['download_url']}#page={item['page']}",
            qualification_id=identifier,
            qualification_type="국가기술자격",
            exam_title=f"{item['name']} {phase_label}시험",
            exam_kind=item["kind"],
            round_label=f"제{item['round']}회" if item["kind"] == "정기검정"
            else f"수시 제{item['round']}회",
            phase=item["phase"], phase_raw=phase_label,
            schedule_year="2027", schedule_year_basis="official_2027_plan",
            registration_start=item["registration_start"],
            registration_end=item["registration_end"],
            online_registration_start=item["registration_start"],
            online_registration_end=item["registration_end"],
            online_registration_raw=(f"{item['registration_start']}~"
                                     f"{item['registration_end']}"),
            exam_date_raw=(f"{item['exam_start']}~{item['exam_end']}"
                           if item["exam_start"] != item["exam_end"]
                           else item["exam_start"]),
            exam_start=item["exam_start"], exam_end=item["exam_end"],
            result_date=item["result_date"],
        )
        events.append(event)
    unique_qualifications = {event["qualification_id"] for event in events}
    by_institution = Counter(item["institution"] for item in records)
    if len(unique_qualifications) != 38 or len(records) != 126:
        raise ValueError("Reviewed 2027 non-Q-Net coverage count changed")
    report = {
        "official_notice": SOURCE_PAGE,
        "source_pdf": source["download_url"],
        "sha256": source["sha256"],
        "source_pages": DATE_PAGES,
        "event_count": len(events),
        "qualification_count": len(unique_qualifications),
        "events_by_institution": dict(sorted(by_institution.items())),
        "excluded": {
            "korcham_local_rolling_qualifications": 10,
            "korcham_2027_no_exam": ["전자상거래관리사1급"],
            "kosha_2027_no_exam": ["타워크레인설치·해체기능사"],
            "kca_school_only_exemption_round": 3,
            "kdata_final_result_dates": "PDF prints 2026 for 2027 exams; omitted",
        },
        "records": [{key: item[key] for key in
                     ("institution", "name", "round", "phase", "page",
                      "exam_start", "exam_end", "result_date", "note")}
                    for item in records],
    }
    return events, report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    source = source_document()
    document = fitz.open(PDF)
    validate_pdf(document)
    connection = sqlite3.connect(DB)
    try:
        connection.execute("PRAGMA foreign_keys=ON")
        events, report = build_events(connection, source)
        report["imported"] = bool(args.do_import)
        AUDIT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8")
        if args.do_import:
            with connection:
                upsert_source(connection, {
                    "id": SOURCE_ID,
                    "title": "고용노동부 2027 국가기술자격 검정시행계획: Q-Net 외 시행기관",
                    "provider": "고용노동부",
                    "source_url": SOURCE_PAGE,
                    "raw_path": str(PDF.relative_to(ROOT)).replace("\\", "/"),
                    "retrieved_at_kst": source["retrieved_at_kst"],
                    "source_modified_at": "2026-11-23",
                    "sha256": source["sha256"],
                    "rows": len(events),
                })
                connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
                connection.executemany(INSERT_EVENT, events)
        print(json.dumps({"event_count": len(events),
                          "qualification_count": report["qualification_count"],
                          "imported": bool(args.do_import), "audit": str(AUDIT)},
                         ensure_ascii=False))
    finally:
        connection.close()


if __name__ == "__main__":
    main()
