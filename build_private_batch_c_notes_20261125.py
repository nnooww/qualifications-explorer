"""Turn the batch-C PQI audit into qualification-scoped, cautious source notes."""

from __future__ import annotations

import hashlib
import json
import re
import zipfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
AUDIT = ROOT / "audit_private_batch_c_20261125.json"
OUTPUT = ROOT / "private_batch_c_schedule_sources_20261125.json"
GUIDE_AUDIT = ROOT / "audit_private_batch_c_official_guides_20261125.json"
MYEDU_RAW = ROOT / "raw" / "private_batch_c_myedu_no_exam_20261125.html"
MYEDU_SHA = "7c364b4c6f0b1322a4016629b998355ba1665a1ddb779cf8d7cf08f6abf0cecc"
MYEDU_URL = "https://m.baeoomup.co.kr/license/license01.asp"
KCF_URL = "https://www.kcf153.com/%EC%A0%84%EB%AC%B8%EA%B0%80-%ED%8A%B9%EB%B3%84%EA%B5%90%EC%9C%A1%EA%B3%BC%EC%A0%95"
KST = timezone(timedelta(hours=9))


def myedu_numbers() -> set[str]:
    content = MYEDU_RAW.read_bytes()
    if hashlib.sha256(content).hexdigest() != MYEDU_SHA:
        raise ValueError("Official Myedu qualification list changed")
    text = BeautifulSoup(content.decode("utf-8"), "html.parser").get_text(" ", strip=True)
    if not all(value in text for value in (
        "이수만으로 시험없이 자격증 취득이 가능합니다",
        "학점은행제 과정 이수 후", "별도의 수강이나 시험 없이",
        "주식회사 마이에듀", "민간자격증 목록",
    )):
        raise ValueError("Official Myedu completion-only method changed")
    return set(re.findall(r"\b\d{4}-\d{6}\b", text))


def main() -> None:
    audit = json.loads(AUDIT.read_text(encoding="utf-8"))
    items = audit["items"]
    if audit["qualifications_checked"] != 375 or len(items) != 375:
        raise ValueError("Five-issuer PQI audit is incomplete")
    if any(item["status"] == "pqi_detail_check_failed" for item in items):
        raise ValueError("A PQI detail still needs verification")
    if any(item["status"] == "pqi_schedule_text_review_needed" for item in items):
        raise ValueError("A PQI schedule contains text; review dates manually")
    archive_path = ROOT / audit["archive_path"]
    if hashlib.sha256(archive_path.read_bytes()).hexdigest() != audit["archive_sha256"]:
        raise ValueError("PQI archive SHA differs from audit")
    with zipfile.ZipFile(archive_path) as archive:
        if set(archive.namelist()) != {item["archive_member"] for item in items}:
            raise ValueError("PQI archive members differ from registration audit")
        for item in items:
            if hashlib.sha256(archive.read(item["archive_member"])).hexdigest() != item["pqi_sha256"]:
                raise ValueError(f"PQI detail SHA differs: {item['id']}")
    official_no_exam = myedu_numbers()
    by_qualification = {}
    counts = Counter()
    myedu_current = {item["registration_number"] for item in items
                     if item["issuer"] == "주식회사 마이에듀"}
    if len(official_no_exam & myedu_current) != 42:
        raise ValueError("Myedu current listed qualifications changed")
    for item in items:
        issuer = item["issuer"]
        if issuer == "주식회사 마이에듀" and item["registration_number"] in official_no_exam:
            source = {
                "url": MYEDU_URL,
                "label": "마이에듀 등록 민간자격 발급 안내",
                "kind": "issuer_course_guide",
                "status_label": "수료 후 발급 안내",
                "note": (
                    "이 등록번호는 마이에듀 공식 자격 목록에 있습니다. 해당 안내는 학점은행제 과정 "
                    "수료 후 별도 시험 없이 발급 신청할 수 있다고 설명합니다. 이수 과목과 실제 발급 요건은 "
                    "기관에서 확인해야 합니다."
                ),
            }
            counts["myedu_official_no_separate_exam"] += 1
        elif issuer == "사회단체 한국교육복지문화진흥재단":
            source = {
                "url": KCF_URL,
                "label": "한국교육복지문화진흥재단 자격취득 교육과정",
                "kind": "issuer_course_guide",
                "status_label": "과정별 평가 확인",
                "note": (
                    "재단의 2026년 월별 자격취득 특별과정에는 교육 날짜가 안내됩니다. "
                    "그 날짜를 이 등록번호의 시험일로 확정할 근거는 없으며, 평가 방식과 응시 시점은 "
                    "해당 과정 및 재단에서 확인해야 합니다."
                ),
            }
            counts["kcf_issuer_course_notice"] += 1
        else:
            why = (
                "마이에듀의 별도 시험 없는 수료형 공식 목록에는 이 등록번호가 없어, "
                "이 자격의 응시 방식은 별도로 확인해야 합니다."
                if issuer == "주식회사 마이에듀" else
                "PQI 검정시행일정 칸에 시험 날짜가 없고, 이 자격의 개별 시험 공고와 "
                "응시 방식을 확인하지 못했습니다."
                if issuer in {"한국능력교육진흥원", "국제문화교육협회", "대구한의대학교"} else
                "이 자격의 시험 공고와 응시 방식을 별도로 확인해야 합니다."
            )
            source = {
                "url": item["pqi_url"],
                "label": "PQI 등록번호 및 발급기관 정보",
                "kind": "pqi_registration",
                "status_label": "자격별 시험 확인 필요",
                "note": f"PQI에서 현재 등록번호와 발급기관을 대조했습니다. {why}",
            }
            counts["pqi_identity_only"] += 1
        if item["id"] in by_qualification:
            raise ValueError(f"Duplicate qualification ID: {item['id']}")
        by_qualification[item["id"]] = source
    OUTPUT.write_text(json.dumps({
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "scope": "Five current PQI issuer groups; source notes are not exam dates",
        "by_qualification": by_qualification,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    GUIDE_AUDIT.write_text(json.dumps({
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "pqi_audit": str(AUDIT.relative_to(ROOT)).replace("\\", "/"),
        "pqi_archive_sha256": audit["archive_sha256"],
        "exact_current_qualifications": len(items),
        "official_guide_counts": dict(counts),
        "myedu_official_url": MYEDU_URL,
        "myedu_raw": str(MYEDU_RAW.relative_to(ROOT)).replace("\\", "/"),
        "myedu_sha256": MYEDU_SHA,
        "kcf_official_course_url": KCF_URL,
        "kcf_access": "The official page is web-indexed; a direct raw download returned HTTP 403. It publishes a course date, not an exam date.",
        "future_exam_events_imported": 0,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"qualifications": len(items), "counts": dict(counts)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
