"""Build exact-registration source notes for the fifth private issuer audit batch."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import zipfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
PQI_AUDIT = ROOT / "audit_private_batch_d_20261125.json"
EXAM_AUDIT = ROOT / "audit_private_batch_d_kopei_20261127.json"
OUTPUT = ROOT / "private_batch_d_schedule_sources_20261125.json"
GUIDE_AUDIT = ROOT / "audit_private_batch_d_official_guides_20261127.json"
KST = timezone(timedelta(hours=9))
GONR_PAGE = "https://www.gonr.kr/main/page.html?pid=93"
GONR_RAW = ROOT / "raw/private_batch_d_gonr_exam_schedule_20261127.jpg"
GONR_SHA = "ff70605b7650c6e5b927339bb6435264bc203311116831422e43ecb736f78640"
GONR_HTML = ROOT / "raw/private_batch_d_gonr_exam_schedule_page_20261127.html"
GONR_HTML_SHA = "fd914c3905112c360f1199f10d56ea79080fe19ca275bc306ac8eeea4645e2fb"
GONR_LIST = ROOT / "raw/private_batch_d_gonr_registration_20261127.jpg"
GONR_LIST_SHA = "dc8f43104255ad919f7da48d3a12ebdee2266af9392ba8d624b75c5f0f9e8fc2"
MODOO_RAW = ROOT / "raw/private_batch_d_modoo_closed_20261127.html"
MODOO_SHA = "fa26d1417b43bd1a93b5d59906a85de4cd38abddb83605fc3e837b1ab1c74506"
KECA_AUDIT = ROOT / "audit_private_batch_d_keca_links_20261127.json"


def check_hash(path: Path, expected: str) -> bytes:
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != expected:
        raise ValueError(f"Archived official source changed: {path}")
    return content


def main() -> None:
    pqi = json.loads(PQI_AUDIT.read_text(encoding="utf-8"))
    exam = json.loads(EXAM_AUDIT.read_text(encoding="utf-8"))
    items = pqi["items"]
    if pqi["qualifications_checked"] != 349 or len(items) != 349:
        raise ValueError("Batch D PQI audit is incomplete")
    if set(pqi["status_counts"]) != {"pqi_schedule_site_link_only", "pqi_schedule_field_empty"}:
        raise ValueError("A PQI schedule field needs manual review")
    archive_path = ROOT / pqi["archive_path"]
    check_hash(archive_path, pqi["archive_sha256"])
    with zipfile.ZipFile(archive_path) as archive:
        if set(archive.namelist()) != {item["archive_member"] for item in items}:
            raise ValueError("PQI detail archive member mismatch")
        for item in items:
            if hashlib.sha256(archive.read(item["archive_member"])).hexdigest() != item["pqi_sha256"]:
                raise ValueError(f"PQI detail hash mismatch: {item['id']}")
    if exam["total_qualifications"] != 37 or exam["total_events"] != 371 or not exam["imported"]:
        raise ValueError("Official psychology course exam import is incomplete")
    scheduled = {}
    for site in exam["sites"]:
        for name, number in site["registration_numbers"].items():
            identifier = f"P:{number}"
            if identifier in scheduled:
                raise ValueError("A registration is listed on both issuer sites")
            scheduled[identifier] = {"name": name, **site}
    if len(scheduled) != 37:
        raise ValueError("Psychology exact registration count differs")
    check_hash(GONR_RAW, GONR_SHA)
    html = check_hash(GONR_HTML, GONR_HTML_SHA)
    if "/wysiwyg/PEG/se2_17930644248410.jpg" not in html.decode("euc-kr", "replace"):
        raise ValueError("Gonr official schedule image link changed")
    check_hash(GONR_LIST, GONR_LIST_SHA)
    modoo = BeautifulSoup(check_hash(MODOO_RAW, MODOO_SHA), "html.parser")
    if "2025년 6월 26일 종료" not in modoo.get_text(" ", strip=True):
        raise ValueError("Archived modoo closure notice changed")
    keca = json.loads(KECA_AUDIT.read_text(encoding="utf-8"))
    if (keca["records_checked"] != 45 or keca["title_year_counts"] != {"2017": 45}
            or keca["name_in_title_count"] != 45):
        raise ValueError("Issuer-linked 2017 notices need review")
    keca_archive = ROOT / keca["archive_path"]
    check_hash(keca_archive, keca["archive_sha256"])
    keca_items = {record["id"]: record for record in keca["items"]}
    with zipfile.ZipFile(keca_archive) as archive:
        if set(archive.namelist()) != {record["archive_member"] for record in keca_items.values()}:
            raise ValueError("Issuer 2017 notice archive member mismatch")
        for record in keca_items.values():
            if hashlib.sha256(archive.read(record["archive_member"])).hexdigest() != record["sha256"]:
                raise ValueError(f"Issuer 2017 notice hash mismatch: {record['id']}")
    by_qualification = {}
    counts = Counter()
    with sqlite3.connect(ROOT / "catalog.sqlite3") as connection:
        connection.row_factory = sqlite3.Row
        for item in items:
            row = connection.execute(
                "SELECT id,name,registration_number,managing_body,status FROM qualification WHERE id=?",
                (item["id"],),
            ).fetchone()
            if (not row or row["name"] != item["name"]
                    or row["registration_number"] != item["registration_number"]
                    or row["managing_body"] != item["issuer"]
                    or row["status"] != "등록완료"):
                raise ValueError(f"Current PQI identity mismatch: {item['id']}")
            if item["id"] in scheduled:
                linked = scheduled[item["id"]]
                if linked["name"] != item["name"] or item["issuer"] != "한국심리교육협회":
                    raise ValueError(f"Issuer course/PQI identity mismatch: {item['id']}")
                source = {
                    "url": linked["schedule_url"],
                    "label": "발급기관 2026 수강반별 시험기간",
                    "kind": "issuer_course_exam_schedule",
                    "status_label": "수강반 시험기간 안내",
                    "note": (
                        "발급기관의 자격목록과 PQI에서 자격명, 발급기관, 등록번호를 대조했습니다. "
                        "표의 날짜는 4주, 5주 또는 6주 과정의 수강반별 시험기간입니다. "
                        "본인 수강반, 응시 등급과 신청 가능 여부는 발급기관에서 확인해야 합니다."
                    ),
                }
                counts["psychology_dated_course_windows"] += 1
            elif item["issuer"] == "(사)가온누리":
                source = {
                    "url": GONR_PAGE,
                    "label": "가온누리 2026 검정일정 안내",
                    "kind": "issuer_recurring_exam_guide",
                    "status_label": "기관 정기 검정 안내",
                    "note": (
                        "발급기관은 2026년 기준 법정 공휴일을 제외한 매주 금요일 검정, "
                        "해당 주 수요일 18시 이전 접수와 교육 수료 조건을 안내합니다. "
                        "이 등록번호와 등급에 실제로 적용되는지 개별 공고가 확인되지 않아 "
                        "향후 금요일을 이 자격의 확정 시험일로 저장하지 않았습니다."
                    ),
                }
                counts["gonr_recurring_guide_no_exact_exam"] += 1
            elif item["id"] in keca_items:
                source = {
                    "url": keca_items[item["id"]]["url"],
                    "label": "발급기관 자격별 과거 시험 공고",
                    "kind": "issuer_notice",
                    "status_label": "2017년 공고만 확인",
                    "registration_url": item["pqi_url"],
                    "note": (
                        "발급기관이 이 자격명으로 게시한 공고는 2017년도 자료입니다. "
                        "현재 등록된 자격번호는 PQI에서 대조했으며, "
                        "2026년 이후 시험 날짜는 확인되지 않아 과거 날짜를 저장하지 않았습니다."
                    ),
                }
                counts["keca_linked_2017_notice_no_future_exam"] += 1
            else:
                why = (
                    "PQI에 연결된 예전 modoo 홈페이지는 2025년 6월 26일 종료되었습니다. "
                    "새 공식 시험 공고와 시험 방식을 확인하지 못했습니다."
                    if item["issuer"] == "한국미디어창업연구소" else
                    "발급기관의 2026 수강반 시험표에서 이 등록번호를 자격명과 함께 확인하지 못했습니다. "
                    "이 자격의 별도 시험 공고와 응시 방식도 확인하지 못했습니다."
                    if item["issuer"] == "한국심리교육협회" else
                    "PQI 검정시행일정 칸에 시험 날짜가 없고, 공식 발급기관 시험 공고도 확인하지 못했습니다."
                )
                source = {
                    "url": item["pqi_url"],
                    "label": "PQI 등록번호 및 발급기관 정보",
                    "kind": "pqi_registration",
                    "status_label": "자격별 시험 확인 필요",
                    "note": f"PQI에서 현재 자격명, 등록번호와 발급기관을 대조했습니다. {why}",
                }
                counts[f"pqi_identity_only:{item['issuer']}"] += 1
            if item["id"] in by_qualification:
                raise ValueError(f"Duplicate current registration: {item['id']}")
            by_qualification[item["id"]] = source
        exact_event_ids = {row[0] for row in connection.execute(
            "SELECT DISTINCT qualification_id FROM exam_event "
            "WHERE source_id IN ('npkopei-2026-course-exam-windows', 'kopei-2026-course-exam-windows')"
        )}
        if exact_event_ids != set(scheduled):
            raise ValueError("Dated event qualifications differ from source notes")
    OUTPUT.write_text(json.dumps({
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "scope": "All 349 current PQI registrations for five issuers; official issuer guide notes are not unverified individual exam dates",
        "by_qualification": dict(sorted(by_qualification.items())),
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    GUIDE_AUDIT.write_text(json.dumps({
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "pqi_archive_sha256": pqi["archive_sha256"],
        "exact_current_qualifications": len(items),
        "official_guide_counts": dict(sorted(counts.items())),
        "gonr_schedule_url": GONR_PAGE,
        "gonr_schedule_image": str(GONR_RAW.relative_to(ROOT)).replace("\\", "/"),
        "gonr_schedule_sha256": GONR_SHA,
        "gonr_current_qualification_list_url": "https://www.gonr.kr/main/page.html?pid=26",
        "gonr_current_qualification_list_image": str(GONR_LIST.relative_to(ROOT)).replace("\\", "/"),
        "gonr_current_qualification_list_sha256": GONR_LIST_SHA,
        "gonr_no_import_reason": "The weekly rule is issuer-wide but does not explicitly assign each registered qualification and grade to every Friday. The qualification introduction also requires course completion before the exam.",
        "modoo_closed_raw": str(MODOO_RAW.relative_to(ROOT)).replace("\\", "/"),
        "modoo_closed_sha256": MODOO_SHA,
        "keca_legacy_notices_archive_sha256": keca["archive_sha256"],
        "keca_legacy_notices_checked": keca["records_checked"],
        "psychology_2026_exam_events": exam["total_events"],
        "future_exam_events_imported_by_this_script": 0,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"qualifications": len(items), "counts": dict(counts)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
