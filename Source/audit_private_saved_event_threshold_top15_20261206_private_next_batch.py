"""Read-only audit of popular private credentials with saved future exams.

The acquisition threshold is met by a single PQI grade-year row above 1,000
or an official cumulative count of distinct acquirers above 1,000. This audit
does not add counts across grades or years, and does not mutate the catalog.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

import fitz
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw" / "private_saved_event_threshold_top15_20261206_private_next_batch"
OUTPUT = ROOT / "audit_private_saved_event_threshold_top15_20261206_private_next_batch.json"
AS_OF = "2026-12-06"
IDS = [
    "P:2023-004792", "P:2008-0047", "P:2025-006210",
    "P:2008-0239", "P:2008-0261", "P:2008-0213",
    "P:2015-001262", "P:2022-001160", "P:2008-0260",
    "P:2011-0461", "P:2013-2419", "P:2010-0438",
    "P:2021-001872", "P:2010-0137", "P:2008-0437",
]
PQI_LINKS = json.loads((ROOT / "pqi_detail_links.json").read_text(encoding="utf-8"))["by_qualification"]


def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def relative(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def normalized(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    return re.sub(r"[^0-9A-Za-z가-힣]", "", text)


def pqi_acquisition_rows(soup: BeautifulSoup) -> list[dict]:
    for table in soup.find_all("table"):
        rows = [[cell.get_text(" ", strip=True) for cell in tr.find_all(["td", "th"])]
                for tr in table.find_all("tr")]
        if not rows or rows[0][:2] != ["검정연도", "자격등급"]:
            continue
        result = []
        for cells in rows[1:]:
            if len(cells) == 7 and re.fullmatch(r"20\d\d", cells[0]) and re.fullmatch(r"[\d,]+", cells[5]):
                result.append({"year": int(cells[0]), "grade": cells[1],
                               "acquirers": int(cells[5].replace(",", ""))})
        if not result:
            raise ValueError("PQI acquisition table has no usable rows")
        return result
    raise ValueError("PQI acquisition table absent")


def pqi_record(qid: str, catalog_issuer: str, catalog_grade: str) -> dict:
    path = RAW / f"pqi_{qid[2:]}.html"
    raw = path.read_bytes()
    soup = BeautifulSoup(raw.decode("utf-8"), "html.parser")
    first_row = [cell.get_text(" ", strip=True) for cell in soup.find("tr").find_all(["td", "th"])]
    page_text = soup.get_text(" ", strip=True)
    if first_row[0] != "자격명" or first_row[2] != "자격발급기관":
        raise ValueError(f"PQI identity layout changed: {qid}")
    number = qid[2:]
    part1, part2 = number.split("-", 1)
    if not re.search(rf"{part1}\s*-\s*{part2}", page_text):
        raise ValueError(f"PQI registration mismatch: {qid}")
    pqi_issuer = first_row[3].split("(TEL")[0].strip()
    if normalized(pqi_issuer) != normalized(catalog_issuer):
        raise ValueError(f"PQI issuer mismatch: {qid}, {pqi_issuer!r}, {catalog_issuer!r}")
    grade_tokens = [token.strip() for token in catalog_grade.split(",")]
    if not all(token in page_text for token in grade_tokens):
        raise ValueError(f"PQI current grade mismatch: {qid}, {catalog_grade!r}")
    rows = pqi_acquisition_rows(soup)
    best = max(rows, key=lambda item: item["acquirers"])
    return {
        "url": f"https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId={PQI_LINKS[qid]}",
        "raw_path": relative(path),
        "raw_sha256": sha256(raw),
        "registered_number_verified": number,
        "issuer_verified": pqi_issuer,
        "current_grade_tokens_verified": grade_tokens,
        "acquisition_row_count": len(rows),
        "largest_single_grade_single_year": best,
        "one_grade_year_over_1000": best["acquirers"] > 1000,
    }


def origin_official_cumulative() -> dict:
    """Archive the 2014 Customs Service aggregate without claiming uniqueness."""
    path = RAW / "origin_2014_customs_report.pdf"
    raw = path.read_bytes()
    if not raw.startswith(b"%PDF-"):
        raise ValueError("Official Customs Service report is not a PDF")
    # The web-indexed PDF text states that the first 11 examinations produced
    # 1,701 passers. The PDF scan's local text extraction is partially garbled.
    return {
        "url": "https://www.customs.go.kr/upload/ftaportalkor/ebook/FTA-report-6.pdf#page=87",
        "raw_path": relative(path),
        "raw_sha256": sha256(raw),
        "report_year": 2014,
        "official_reported_aggregate_passers": 1701,
        "scope": "First eleven 원산지관리사 exams through April 2014",
        "source_phrase": "총 11회에 걸쳐 총 1,701명의 합격자를 배출",
        "unique_distinct_acquirers_explicit": False,
        "verdict": "hold_pending_explicit_unique_count_or_single_grade_year_over_1000",
        "note": "This is the agency's own aggregate, not a sum computed in this audit; the source does not explicitly de-duplicate repeat passers.",
        "issuer_renewal_notice_url": "https://www.ftaedu.or.kr/bskin2/?boardDataIDX=5002&boardIDX=2&boardType=A&noticeYN=Y&type=view",
        "issuer_renewal_note": "The current issuer says the credential renews through continuing education after five years; that makes reexamination less necessary, but does not prove the 2014 aggregate has unique persons.",
    }


def pdf_evidence(filename: str, url: str, page: int, required: tuple[str, ...]) -> dict:
    path = RAW / filename
    raw = path.read_bytes()
    if not raw.startswith(b"%PDF-"):
        raise ValueError(f"Not a PDF: {filename}")
    doc = fitz.open(stream=raw, filetype="pdf")
    text = doc[page - 1].get_text()
    if not all(fragment in text for fragment in required):
        raise ValueError(f"PDF evidence text absent: {filename}, {required}")
    return {"url": url, "raw_path": relative(path), "raw_sha256": sha256(raw),
            "pdf_page": page, "required_text_verified": list(required)}


def tpac_government_evidence() -> dict:
    source = pdf_evidence(
        "tpac_fsc_2026_aml_education_appendix.pdf",
        "https://www.fsc.go.kr/comm/getFile?fileNo=8&fileTy=ATTACH&srvcId=BBSTY1&upperNo=86319",
        5, ("TPAC", "1,631", "1,133", "2,764"),
    )
    issuer_url = "https://www.kbi.or.kr/platformWeb/Qual.do?cmd=openPage&p_dYy=2026&p_iQlfn=28&p_qNum=10&pageName=qualInfo"
    issuer_path = RAW / "tpac_kbi_qualification_guide.html"
    issuer_raw = issuer_path.read_bytes()
    if b"2023-004792" not in issuer_raw:
        raise ValueError("KBI TPAC registration absent")
    pqi_path = RAW / "pqi_2023-004792.html"
    rows = pqi_acquisition_rows(BeautifulSoup(pqi_path.read_text(encoding="utf-8"), "html.parser"))
    by_year = {year: [row for row in rows if row["year"] == year] for year in (2024, 2025)}
    if sum(row["acquirers"] for row in by_year[2024]) != 1631 or sum(row["acquirers"] for row in by_year[2025]) != 1133:
        raise ValueError("FIU annual TPAC totals do not equal PQI grade rows")
    return {
        "government_source": source,
        "issuer_source": {"url": issuer_url, "raw_path": relative(issuer_path),
                          "raw_sha256": sha256(issuer_raw)},
        "government_reported_annual_all_grade_acquirers": {"2024": 1631, "2025": 1133},
        "government_reported_cumulative_exam_passers": 2764,
        "pqi_grade_rows_by_year": {str(year): by_year[year] for year in by_year},
        "annual_government_totals_equal_pqi_grade_sums": True,
        "unique_distinct_persons_explicit": False,
        "verdict": "hold_multi_grade_and_multi_year_aggregates_not_distinct_unique_count",
        "note": "The official figures are exam passers, not course completers. KBI lists four mutually exclusive score grades per sitting and allows reassessment after certification expiry. The reports do not explicitly de-duplicate persons across sittings or years.",
    }


def financial_analyst_workforce_evidence() -> dict:
    source = pdf_evidence(
        "kofia_2023_financial_workforce_report.pdf",
        "https://www.fnet.or.kr/kmfiledir/133497499585701393_2023%20%EA%B8%88%EC%9C%B5%EC%9D%B8%EB%A0%A5%EA%B8%B0%EC%B4%88%ED%86%B5%EA%B3%84%20%EB%B6%84%EC%84%9D_%EC%B5%9C%EC%A2%85.pdf",
        153, ("금융투자분석사", "1,063"),
    )
    return {
        "research_report_source": source,
        "reported_financial_firm_workers_with_financial_analyst_status_in_2022": 1063,
        "report_scope_note": "Financial qualification exam passers employed in financial companies; the report does not print PQI registration 2013-2419.",
        "professional_registration_rule_url": "https://law.kofia.or.kr/service/law/detailArticlePrint.do?contentSeq=279228&historySeq=1659&seq=138",
        "professional_registration_rule_note": "KOFIA rules also allow financial-analyst professional registration through non-exam routes; the professional workforce count cannot be mapped exactly to exam credential P:2013-2419.",
        "verdict": "hold_registration_specific_acquirer_count_unproven",
    }


def kpc_official_roster_evidence() -> dict:
    path = RAW / "kpc_public_count_sanitized.json"
    raw = path.read_bytes()
    snapshot = json.loads(raw)
    chosen = snapshot["selected_aggregate"]
    control = snapshot["negative_control_aggregate"]
    distinct = snapshot["distinct_person_lower_bound_check"]
    if snapshot["pqi_registration_number"] != "2010-0137":
        raise ValueError("KPC registration bridge changed")
    if chosen["total_record_count"] <= 1000 or control["total_record_count"] != 0:
        raise ValueError("KPC public roster threshold/filter changed")
    if not all(chosen[key] for key in (
        "first_page_all_license_prefix_matches", "first_page_all_valid_status",
        "first_page_user_ids_distinct",
    )):
        raise ValueError("KPC roster sample did not pass checks")
    if distinct["distinct_user_ids"] <= 1000 or distinct["distinct_license_numbers"] <= 1000:
        raise ValueError("KPC directly checked distinct-person count is insufficient")
    return {
        "issuer_public_list_url": snapshot["official_public_list_url"],
        "issuer_registration_url": snapshot["official_registration_page_url"],
        "api_url": snapshot["api_url"],
        "public_api_request": chosen["request_public_parameters"],
        "api_response_sha256_not_archived_due_to_personal_data": chosen["response_sha256_not_archived_due_to_personal_data"],
        "sanitized_snapshot_path": relative(path),
        "sanitized_snapshot_sha256": sha256(raw),
        "captured_at_kst": snapshot["captured_at_kst"],
        "published_valid_kpc_coach_records": chosen["total_record_count"],
        "checked_pages": distinct["pages_checked"],
        "directly_checked_distinct_persons": distinct["distinct_user_ids"],
        "directly_checked_distinct_licenses": distinct["distinct_license_numbers"],
        "negative_control_records": control["total_record_count"],
        "first_page_filter_and_distinct_user_checks_passed": True,
        "issuer_list_semantics": snapshot["official_list_semantics"],
        "lower_bound_distinct_current_holders": distinct["distinct_user_ids"],
        "verdict": "threshold_proven_by_official_unique_roster_lower_bound",
        "privacy": snapshot["privacy"],
    }


def main() -> None:
    db = sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    source_cache: dict[str, dict] = {}
    entries = []
    for rank, qid in enumerate(IDS, 1):
        q = db.execute(
            "SELECT id,name,grade,managing_body,status FROM qualification WHERE id=?", (qid,)
        ).fetchone()
        if q is None or q["status"] != "등록완료":
            raise ValueError(f"Inactive or missing qualification: {qid}")
        if db.execute("SELECT 1 FROM qualification_acquisition_evidence WHERE qualification_id=?", (qid,)).fetchone():
            raise ValueError(f"Already has stronger acquisition evidence: {qid}")
        prior = db.execute(
            "SELECT period_year,annual_reported_count,highest_grade_reported_count,verdict,source_id "
            "FROM private_acquisition_evidence WHERE qualification_id=?", (qid,)
        ).fetchone()
        if prior and prior["highest_grade_reported_count"] is not None and prior["highest_grade_reported_count"] > 1000:
            raise ValueError(f"Existing grade-year already over threshold: {qid}")
        pqi = pqi_record(qid, q["managing_body"], q["grade"])
        events = []
        for event in db.execute(
            "SELECT id,source_id,exam_title,round_label,phase,registration_start,registration_end,"
            "exam_start,exam_end,result_date,source_record_url FROM exam_event "
            "WHERE qualification_id=? AND exam_start>=? ORDER BY exam_start,id", (qid, AS_OF)
        ):
            source_id = event["source_id"]
            if source_id not in source_cache:
                source = db.execute("SELECT * FROM source_dataset WHERE id=?", (source_id,)).fetchone()
                if source is None:
                    raise ValueError(f"Missing event source: {source_id}")
                path = ROOT / source["raw_path"]
                actual = sha256(path.read_bytes())
                if actual != source["sha256"]:
                    raise ValueError(f"Event source hash mismatch: {source_id}")
                source_cache[source_id] = {
                    "title": source["title"], "provider": source["provider"],
                    "source_url": source["source_url"], "raw_path": relative(path),
                    "raw_sha256_verified": actual,
                    "retrieved_at_kst": source["retrieved_at_kst"],
                }
            events.append({key: event[key] for key in event.keys()})
        if not events:
            raise ValueError(f"Selected qualification lacks a future event: {qid}")
        kpc_roster = kpc_official_roster_evidence() if qid == "P:2010-0137" else None
        decision = ("threshold_proven_by_single_grade_year" if pqi["one_grade_year_over_1000"]
                    else "threshold_proven_by_official_unique_roster_lower_bound" if kpc_roster
                    else "hold_pending_official_distinct_cumulative_count")
        entry = {
            "display_rank_in_selected_cohort": rank,
            "qualification_id": qid, "name": q["name"], "grade": q["grade"],
            "issuer": q["managing_body"], "catalog_status": q["status"],
            "prior_private_acquisition_evidence": dict(prior) if prior else None,
            "pqi": pqi, "saved_future_events": events,
            "saved_future_event_count": len(events), "decision": decision,
        }
        if qid == "P:2010-0438":
            entry["customs_report_official_aggregate"] = origin_official_cumulative()
        if qid == "P:2013-2419":
            entry["financial_workforce_report_candidate"] = financial_analyst_workforce_evidence()
        if qid == "P:2025-006210":
            entry["issuer_acquisition_check"] = {
                "issuer_url": "https://license.kpc.or.kr/nasec/qlfint/qlfint/selectAibt.do?pageKind=announcement",
                "official_2026_calendar_url": "https://license.kpc.or.kr/nasec/rceptexmncnfirm/selectExprschdul.do?year=2026",
                "finding": "Issuer confirms registration 2025-006210 and grades 1 and 2, but has not published grade-specific 2026 or cumulative distinct acquirer totals. AI-POT statistics are a different qualification and cannot be used.",
                "verdict": "hold_no_official_over_1000_acquirer_count",
            }
        if qid == "P:2011-0461":
            entry["grade_continuity_note"] = (
                "The >1,000 PQI row uses the former IEQ 관리사2급 grade label under this same registration; "
                "the current catalog grade labels are verified separately on the same PQI page."
            )
        if qid == "P:2023-004792":
            entry["renewal_note"] = (
                "Issuer permits reassessment after certification expiry, so cross-year or cross-grade sums "
                "must not be treated as distinct acquirers."
            )
            entry["fiu_government_report"] = tpac_government_evidence()
        if kpc_roster:
            entry["kpc_official_roster"] = kpc_roster
        entries.append(entry)
    summary = {
        "audited_qualifications": len(entries),
        "threshold_proven_by_single_grade_year": sum(e["decision"] == "threshold_proven_by_single_grade_year" for e in entries),
        "threshold_proven_by_official_unique_roster_lower_bound": sum(e["decision"] == "threshold_proven_by_official_unique_roster_lower_bound" for e in entries),
        "held_without_official_distinct_count": sum(e["decision"].startswith("hold_") for e in entries),
        "saved_future_events_audited": sum(e["saved_future_event_count"] for e in entries),
        "held_future_event_count": sum(e["saved_future_event_count"] for e in entries if e["decision"].startswith("hold_")),
        "source_raw_files_hash_verified": len(source_cache),
        "held_ids": [e["qualification_id"] for e in entries if e["decision"].startswith("hold_")],
    }
    report = {
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(),
        "as_of_date_kst": AS_OF,
        "scope": "Top 15 selected visible private registrations with saved future exam events, no qualification_acquisition_evidence, and absent or <=1,000 prior grade-year evidence; excludes previous threshold audit cohort.",
        "policy": "Official cumulative DISTINCT acquirers >1,000, or one PQI grade in one year >1,000. No annual or grade sums are calculated as proof.",
        "summary": summary, "event_sources": source_cache, "entries": entries,
        "recommended_action": "Keep catalog qualifications; saved future events on four held IDs need threshold enforcement review before presentation or reimport. KPC's thirteen events may remain because the issuer's public unique-coach roster establishes a >1,000 lower bound. The Customs Service aggregate is provisional because distinctness is not explicit.",
        "database_mutated": False,
    }
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=True))
    print(OUTPUT)


if __name__ == "__main__":
    main()
