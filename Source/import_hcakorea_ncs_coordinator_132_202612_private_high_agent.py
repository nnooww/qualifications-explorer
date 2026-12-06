"""Verify and optionally import HCA's public online NCS hospital-coordinator exam.

Only the individually listed online sitting is imported. Other December 2026
listings name universities or a high school and are not treated as public rounds.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw/hcakorea_ncs_coordinator_132_202612_private_high_agent"
PQI = RAW / "pqi.html"
IDENTITY = RAW / "qualification.html"
APPLICATIONS = RAW / "official_application_list.html"
ONLINE_EXAMS = RAW / "online_exam_list.html"
AUDIT = ROOT / "audit_hcakorea_ncs_coordinator_132_202612_private_high_agent.json"
PQI_URL = "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=48214"
IDENTITY_URL = "http://hcakorea.org/new/contents/sub0401.php"
APPLICATIONS_URL = "http://hcakorea.org/new/contents/sub0407.php?code=10"
ONLINE_EXAMS_URL = "http://hcakorea.org/new/contents/sub0501.php?t_idx=10"
QID = "P:2017-005497"
ISSUER = "사단법인 병원코디네이터협회"
NAME = "NCS활용병원코디네이터"
SOURCE_ID = "hcakorea-ncs-hospital-coordinator-132-online-2026-private-high-agent"
ACQUISITION_SOURCE_ID = "pqi-hcakorea-ncs-hospital-coordinator-2019-private-high-agent"
EVENT_ID = SOURCE_ID + ":1"
HASHES = {
    PQI: "c9da5de18c3f590ae9e94d38a2a971868b886bc7c3252d2735a47e47c35d2a02",
    IDENTITY: "a30f48eac41c5087ece3c3f63e7fd3aa8e4a011e81e7d967f0cabaf0c9c31aa3",
    APPLICATIONS: "0324fcafd3c717e019871d7f9c1daa9210c8a86ddc15e14be8c2dfeb163f2ec3",
    ONLINE_EXAMS: "833419012ea4cb2052c9c46cbef4aa2beaa17b907c93f1f69b9f21c31e930af2",
}


def _soup(path: Path) -> BeautifulSoup:
    return BeautifulSoup(path.read_bytes(), "html.parser")


def verify_official_sources() -> dict:
    for path, expected in HASHES.items():
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != expected:
            raise ValueError(f"Reviewed official source changed: {path.name}: {actual}")

    pqi = _soup(PQI)
    basic = " ".join(tr.get_text(" ", strip=True) for tr in pqi.select("table.gov_qul_info tr"))
    if ("자격명 NCS활용병원코디네이터" not in basic
            or f"자격발급기관 {ISSUER}" not in basic
            or "등록번호 2017-005497" not in basic):
        raise ValueError("PQI name, issuer, or registration number differs")
    grade_rows = [[td.get_text(" ", strip=True) for td in tr.find_all("td", recursive=False)]
                  for tr in pqi.select("#grdStatTb tbody tr")]
    counts = {(row[0], row[1]): int(row[5].replace(",", ""))
              for row in grade_rows if len(row) == 7}
    if (counts.get(("2019", "단일등급")) != 1296
            or counts.get(("2022", "단일등급")) != 1020
            or counts.get(("2025", "단일등급")) != 979):
        raise ValueError("PQI single-grade acquisition figures differ")

    identity = _soup(IDENTITY).get_text(" ", strip=True)
    for fragment in ("NCS활용 병원코디네이터", "등록번호 2017-005497",
                     "자격발급기관 사단법인 병원코디네이터협회"):
        if fragment not in identity:
            raise ValueError(f"Issuer identity page lacks {fragment}")

    applications = _soup(APPLICATIONS)
    matches = []
    for ul in applications.select("ul.tbody"):
        fields = {li.get("class", [""])[0]: li.get_text(" ", strip=True)
                  for li in ul.find_all("li", recursive=False)}
        if fields.get("round") == "132" and fields.get("title") == "NCS활용 병원코디네이터":
            matches.append(fields)
    if len(matches) != 1:
        raise ValueError("Expected one issuer application row for round 132")
    row = matches[0]
    if (row.get("during") != "2026-12-01 ~ 2026-12-30"
            or row.get("date") != "2026-12-31 10시~22시"
            or row.get("loca") != "온라인"):
        raise ValueError(f"Round 132 online dates/location changed: {row}")

    online = _soup(ONLINE_EXAMS)
    listed = [ul.get_text(" ", strip=True) for ul in online.select("ul.tbody")
              if "NCS활용 병원코디네이터" in ul.get_text(" ", strip=True)
              and "132" in ul.get_text(" ", strip=True)]
    if listed != ["5 NCS활용 병원코디네이터 132 2026-12-31"]:
        raise ValueError(f"Online exam listing does not confirm the sitting: {listed}")

    return {
        "qualification_id": QID,
        "registration_number": "2017-005497",
        "qualification_name": NAME,
        "issuer": ISSUER,
        "registered_grade": "단일등급",
        "pqi_2019_single_grade_acquirers": 1296,
        "pqi_2022_single_grade_acquirers": 1020,
        "pqi_2025_annual_acquirers_separate": 979,
        "round": 132,
        "registration_start": "2026-12-01",
        "registration_end": "2026-12-30",
        "exam_date": "2026-12-31",
        "exam_window": "10시~22시",
        "exam_location": "온라인",
        "round_specific_result_date_published": False,
    }


def build_event(evidence: dict) -> dict:
    event = empty_event(EVENT_ID, SOURCE_ID, 1, NAME, evidence)
    event.update(
        source_record_id="2017-005497:132:online",
        source_record_url=APPLICATIONS_URL,
        qualification_id=QID,
        qualification_type="등록 민간자격",
        exam_title="제132회 NCS활용병원코디네이터 온라인 시험",
        exam_kind="등록 민간자격시험",
        round_label="제132회 온라인",
        phase="written",
        phase_raw="온라인 객관식 100문제",
        schedule_year="2026",
        schedule_year_basis="official_issuer_individual_round",
        registration_start=evidence["registration_start"],
        registration_end=evidence["registration_end"],
        online_registration_raw="2026-12-01 ~ 2026-12-30",
        online_registration_start=evidence["registration_start"],
        online_registration_end=evidence["registration_end"],
        exam_date_raw="2026-12-31 10시~22시",
        exam_start=evidence["exam_date"],
        exam_end=evidence["exam_date"],
        exam_location="온라인",
    )
    return event


def import_event(connection: sqlite3.Connection, event: dict) -> dict:
    evidence = verify_official_sources()
    if event != build_event(evidence):
        raise ValueError("Event differs from the reviewed online round")
    identity = connection.execute(
        "SELECT name,family,managing_body,status,grade,registration_number "
        "FROM qualification WHERE id=?", (QID,),
    ).fetchone()
    expected = (NAME, "private", ISSUER, "등록완료", "단일등급", "2017-005497")
    if identity != expected:
        raise ValueError(f"Catalog PQI identity changed: {identity}")
    duplicate = connection.execute(
        "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
        "AND source_id<>? LIMIT 1", (QID, event["exam_start"], SOURCE_ID),
    ).fetchone()
    if duplicate:
        raise ValueError(f"Another source already records the online sitting: {duplicate[0]}")
    existing = connection.execute(
        "SELECT lower_bound_count,period_end_year,source_id,verdict "
        "FROM qualification_acquisition_evidence WHERE qualification_id=?", (QID,),
    ).fetchone()
    if (existing and existing[2] != ACQUISITION_SOURCE_ID
            and existing[3] == "over_1000_verified"
            and (existing[0] > 1296 or existing[1] > 2019)):
        raise ValueError("Newer or stronger cumulative evidence already exists")
    before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    replaced = connection.execute("SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)).fetchone()[0]
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        for source_id, title, url, path, rows in (
            (ACQUISITION_SOURCE_ID, "PQI NCS활용병원코디네이터 연도별 단일등급 취득현황", PQI_URL, PQI, 1),
            (SOURCE_ID, "병원코디네이터협회 NCS활용병원코디네이터 제132회 온라인 시험목록",
             APPLICATIONS_URL, APPLICATIONS, 1),
        ):
            upsert_source(connection, {
                "id": source_id, "title": title, "provider": "민간자격정보서비스" if path == PQI else ISSUER,
                "source_url": url, "raw_path": path.relative_to(ROOT).as_posix(),
                "retrieved_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
                "source_modified_at": None, "sha256": HASHES[path], "rows": rows,
            })
        connection.execute(
            """INSERT INTO qualification_acquisition_evidence
            (qualification_id,lower_bound_count,period_end_year,source_id,
             source_url,source_sha256,verdict,breakdown_json)
            VALUES (?,?,?,?,?,?,?,?)
            ON CONFLICT(qualification_id) DO UPDATE SET
                lower_bound_count=excluded.lower_bound_count,
                period_end_year=excluded.period_end_year,
                source_id=excluded.source_id,
                source_url=excluded.source_url,
                source_sha256=excluded.source_sha256,
                verdict=excluded.verdict,
                breakdown_json=excluded.breakdown_json""",
            (QID, 1296, 2019, ACQUISITION_SOURCE_ID, PQI_URL, HASHES[PQI],
             "over_1000_verified", json.dumps({
                 "metric": "one_grade_one_year_issuer_reported_acquirers_lower_bound",
                 "registration_number": "2017-005497", "grade": "단일등급",
                 "lower_bound_cohort_year": 2019, "lower_bound_cohort_count": 1296,
                 "cross_check_2022_single_grade_count": 1020,
                 "2025_annual_count_kept_separate": 979,
                 "years_or_grades_summed": False,
                 "not_an_exact_lifetime_distinct_holder_total": True,
             }, ensure_ascii=False)),
        )
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.execute(INSERT_EVENT, event)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("HCA round import violates foreign keys")
        after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if after != before - replaced + 1:
            raise ValueError("HCA round event count changed unexpectedly")
    return {"before": before, "after": after, "replaced": replaced}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    args = parser.parse_args()
    evidence = verify_official_sources()
    event = build_event(evidence)
    outcome = None
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            outcome = import_event(connection, event)
    audit = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "official_sources": [
            {"url": url, "path": path.relative_to(ROOT).as_posix(), "sha256": HASHES[path]}
            for path, url in ((PQI, PQI_URL), (IDENTITY, IDENTITY_URL),
                              (APPLICATIONS, APPLICATIONS_URL), (ONLINE_EXAMS, ONLINE_EXAMS_URL))
        ],
        "evidence": evidence,
        "event_dates": {key: event[key] for key in
                        ("registration_start", "registration_end", "exam_start", "exam_start_time",
                         "exam_location", "result_date")},
        "scope_note": "Only the issuer's online round 132 is imported. Listed college and high-school sittings may be institution-limited. The generic qualification page says results are on the next month's 10th, but the round-specific listing has no result date; NULL is retained.",
        "acquisition_note": "PQI reports 1,296 single-grade acquirers in 2019. A single grade-year alone clears 1,000; no years or grades are summed. The separate 2025 annual count of 979 stays intact.",
        "imported": args.do_import,
        "outcome": outcome,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"verified": True, "qualification_id": QID,
                      "round": 132, "exam_date": event["exam_start"],
                      "imported": args.do_import}, ensure_ascii=False))


if __name__ == "__main__":
    main()
