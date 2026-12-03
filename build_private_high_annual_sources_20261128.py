"""Connect audited high-acquisition private qualifications to honest source notes.

The file produced here contains no inferred exam dates. It is intentionally
limited to current PQI registration numbers absent from existing exact notes.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
AUDIT = ROOT / "audit_private_high_annual_sources_20261128.json"
PRIORITY = ROOT / "audit_private_high_annual_recheck_20261125.json"
NILE = ROOT / "audit_nile_24_highannual_20261125.json"
HOSPITAL = ROOT / "audit_hospitalcoordinator_10_highannual_20261125.json"
OUTPUT = ROOT / "private_high_annual_schedule_sources_20261128.json"
BUILD_AUDIT = ROOT / "audit_private_high_annual_source_notes_20261128.json"
KST = timezone(timedelta(hours=9))
EXISTING_FILES = (
    "non_qnet_schedule_sources.json",
    "private_seven_display_notes_20261125.json",
    "private_six_schedule_sources_20261125.json",
    "private_next_schedule_sources_20261125.json",
    "private_batch_b_schedule_sources_20261125.json",
    "private_batch_c_schedule_sources_20261125.json",
    "private_batch_d_schedule_sources_20261125.json",
    "private_batch_e_schedule_sources_20261125.json",
)


def sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def existing_exact_sources() -> set[str]:
    result = set()
    for filename in EXISTING_FILES:
        path = ROOT / filename
        if not path.exists():
            continue
        keys = set(json.loads(path.read_text(encoding="utf-8")).get("by_qualification", {}))
        if result & keys:
            raise ValueError(f"Already conflicting exact source file: {filename}")
        result.update(keys)
    return result


def source_note(item: dict, nile_ids: set[str], hospital: dict[str, dict]) -> dict:
    identifier = item["id"]
    page = item["page"]
    url = item["source_url"]
    available = page and page.get("status") == 200
    if identifier in nile_ids:
        return {
            "url": url,
            "label": "발급기관 공개 과정 목록",
            "kind": "issuer_home",
            "status_label": "이 등록번호의 과정 미게시",
            "note": (
                "2026년 11월 25일과 28일 발급기관의 공개 과정 목록 원문이 동일했습니다. "
                "이 등록번호가 목록에서 확인되지 않아 다른 과정의 수강기간이나 시험 방식을 "
                "이 자격에 적용하지 않았습니다. 정확한 응시 경로는 발급기관에 확인해야 합니다."
            ),
        }
    if identifier in hospital:
        detail = hospital[identifier]
        if detail["status"] == "provider_course_lists_online_exam_without_common_date":
            return {
                "url": url,
                "label": "교육 제공처의 동명 과정 안내",
                "kind": "provider_access_limited",
                "status_label": "교육처 온라인 시험 안내",
                "note": (
                    "교육 제공처의 동명 과정에는 온라인 시험 안내가 있지만 공개 목록에서 "
                    "현재 개설과 이 등록번호의 일치 여부를 확인하지 못했습니다. "
                    "공통 시험일도 게시되지 않았습니다. 발급기관의 응시 대상을 따로 확인해야 합니다."
                ),
            }
        return {
            "url": url,
            "label": "교육 제공처의 공개 과정 목록",
            "kind": "provider_access_limited",
            "status_label": "등록번호별 과정 확인 필요",
            "note": (
                "2026년 11월 25일 확인한 교육 제공처의 공개 목록에서 이 등록번호에 "
                "해당하는 과정이나 시험표를 찾지 못했습니다. 이 교육처의 다른 과정 날짜를 "
                "이 자격의 시험일로 연결하지 않았습니다."
            ),
        }
    if identifier in {"P:2014-1112", "P:2011-0771"}:
        return {
            "url": url,
            "label": "데이터자격시험 공식 일정",
            "kind": "issuer_calendar",
            "status_label": "다음 시험일 미발표",
            "note": (
                "2026년 11월 28일 공식 일정표는 2026년 회차만 표시했습니다. "
                "이 등록번호의 남은 2026년 시험일과 2027년 확정 일자는 확인되지 않았습니다. "
                "공공데이터 파일의 2027년 갱신 예정일은 시험일이 아닙니다."
            ),
        }
    if identifier == "P:2008-0118":
        return {
            "url": url,
            "label": "한자실력급수 공식 시험표",
            "kind": "issuer_calendar",
            "status_label": "다음 회차 미발표",
            "note": (
                "2026년 11월 28일 공식 회차표의 마지막 시험은 제126회, "
                "2026년 11월 21일입니다. 다음 회차 날짜가 게시되면 확인해야 합니다."
            ),
        }
    if identifier == "P:2020-005716":
        return {
            "url": url,
            "label": "커피관리바리스타 3급 공식 시행규정",
            "kind": "on_demand_exam",
            "status_label": "교육기관 과정별 평가",
            "note": (
                "등록번호 2020-005716의 3급은 인증 교육기관의 과정을 수료하고 "
                "필기 및 실기 평가를 받는 방식입니다. 교육기관별 평가일을 확인해야 합니다. "
                "바리스타 1급 및 2급의 공개 회차는 다른 등록번호입니다."
            ),
        }
    if identifier == "P:2018-005392":
        return {
            "url": url,
            "label": "홈카페마스터 공식 시행규정",
            "kind": "issuer_course_guide",
            "status_label": "과정별 평가 확인",
            "note": (
                "발급기관의 홈카페마스터 규정과 등록번호를 확인했습니다. "
                "2026년 11월 28일 공개 페이지에는 개별 시험일이 없어 "
                "본인이 등록한 과정의 평가일을 확인해야 합니다."
            ),
        }
    if identifier == "P:2008-0221":
        return {
            "url": url,
            "label": "상공회의소한자 공식 시험 안내",
            "kind": "issuer_calendar",
            "status_label": "지역별 상시시험",
            "note": (
                "상공회의소한자는 상시시험으로 운영되며 실제 개설일은 지역 시험장마다 다릅니다. "
                "공식 시험장 조회에서 지역과 접수 가능한 회차를 확인해야 합니다."
            ),
        }
    if identifier == "P:2015-001256":
        return {
            "url": url,
            "label": "대한안전연합 공식 공지",
            "kind": "issuer_home",
            "status_label": "안전요원 시험 공고 확인 필요",
            "note": (
                "2027년 날짜가 표시된 공지는 숲길등산지도사 교육생 모집이며 "
                "안전요원 시험 공고가 아닙니다. 이 등록번호의 다음 시험일은 "
                "발급기관의 개별 공고에서 확인해야 합니다."
            ),
        }
    if identifier == "P:2010-0266":
        return {
            "url": url,
            "label": "푸른나무재단 공식 공지",
            "kind": "issuer_home",
            "status_label": "학교폭력상담사 일정 확인 필요",
            "note": (
                "2027년 날짜가 표시된 공지는 UN 청소년 대표단 모집이며 "
                "학교폭력상담사 시험 일정이 아닙니다. 이 자격의 시험일은 "
                "발급기관에 확인해야 합니다."
            ),
        }
    if not available:
        return {
            "url": url,
            "label": "발급기관 공식 확인 경로",
            "kind": "provider_access_limited",
            "status_label": "공개 페이지 재확인 필요",
            "note": (
                "2026년 11월 25일 공식 출처 조사에서 향후 시험일을 확인하지 못했고, "
                "11월 28일 이 페이지의 공개 응답도 얻지 못했습니다. "
                "시험 미시행을 뜻하지 않으므로 발급기관의 최신 공고를 확인해야 합니다."
            ),
        }
    status = item["prior_status"]
    if status in {"center reservation", "center_reservation_or_on_demand"}:
        kind, label = "on_demand_exam", "지역 또는 개인별 응시 확인"
        reason = (
            "2026년 11월 25일 공식 안내에서 지역, 교육기관 또는 개인별 응시 방식이 확인됐습니다. "
            "공통 시험일이 없거나 공개되지 않아 응시 가능한 회차를 해당 기관에서 확인해야 합니다."
        )
    elif status == "no_published_future_date_on_checked_calendar":
        kind, label = "issuer_calendar", "다음 회차 미발표"
        reason = (
            "2026년 11월 25일 기관의 공개 시험표에서 이 자격의 향후 날짜를 확인하지 못했습니다. "
            "11월 28일 공식 페이지 접근 상태를 다시 확인했으며, 새 공고는 원문에서 확인해야 합니다."
        )
    elif status in {"inaccessible", "official_calendar_not_accessible_from_public_page"}:
        kind, label = "provider_access_limited", "공개 일정 접근 제한"
        reason = (
            "2026년 11월 25일 공식 공개 화면에서 이 등록번호의 향후 시험일을 확인하지 못했습니다. "
            "11월 28일 페이지 접근 상태를 재확인했으나 개인별 또는 별도 접수 화면의 "
            "일정까지 검증한 것은 아닙니다. 발급기관에 확인해야 합니다."
        )
    else:
        kind, label = "issuer_home", "자격별 공고 확인 필요"
        reason = (
            "2026년 11월 25일 발급기관의 공개 자료에서 이 등록번호의 향후 시험일을 "
            "확인하지 못했습니다. 11월 28일 공식 페이지의 접근 상태를 재확인했습니다. "
            "시험 미시행을 뜻하지 않으며, 새 공고는 발급기관에서 확인해야 합니다."
        )
    return {"url": url, "label": "발급기관 공식 확인 경로", "kind": kind,
            "status_label": label, "note": reason}


def main() -> None:
    audit = json.loads(AUDIT.read_text(encoding="utf-8"))
    nile = json.loads(NILE.read_text(encoding="utf-8"))
    hospital = json.loads(HOSPITAL.read_text(encoding="utf-8"))
    priority = json.loads(PRIORITY.read_text(encoding="utf-8"))
    if audit["qualifications"] != 99 or len(priority["items"]) != 151:
        raise ValueError("Priority audit is incomplete")
    if audit["prior_priority_audit_sha256"] != sha256(PRIORITY.read_bytes()):
        raise ValueError("Prior priority audit changed")
    if audit["prior_nile_audit_sha256"] != sha256(NILE.read_bytes()):
        raise ValueError("Prior issuer course audit changed")
    if audit["prior_hospital_audit_sha256"] != sha256(HOSPITAL.read_bytes()):
        raise ValueError("Prior provider course audit changed")
    page_by_url = {page["url"]: page for page in audit["pages"]}
    for page in audit["pages"]:
        if page.get("raw_path"):
            if sha256((ROOT / page["raw_path"]).read_bytes()) != page["sha256"]:
                raise ValueError(f"Official page archive changed: {page['url']}")
    # A new 2027 string requires manual classification before generating notes.
    future_string_pages = {page["url"] for page in audit["pages"]
                           if page.get("visible_2027_count", 0)}
    if future_string_pages != {"https://kshu.or.kr", "https://www.btf.or.kr/"}:
        raise ValueError(f"Manually review 2027 text: {future_string_pages}")
    for url, other_program in (("https://kshu.or.kr", "숲길등산지도사"),
                               ("https://www.btf.or.kr/", "UN 청소년 대표단")):
        text = BeautifulSoup((ROOT / page_by_url[url]["raw_path"]).read_bytes(),
                             "html.parser").get_text(" ", strip=True)
        if other_program not in text:
            raise ValueError(f"2027 text changed: {url}")
    nile_page = page_by_url[nile["official_catalog_url"]]
    if nile_page.get("sha256") != nile["catalog_sha256"]:
        raise ValueError("Issuer current course catalog changed; manually review")
    existing = existing_exact_sources()
    nile_ids = {item["qualification_id"] for item in nile["items"]}
    hospital_items = {item["qualification_id"]: item for item in hospital["items"]}
    notes = {}
    counts = Counter()
    with sqlite3.connect(ROOT / "catalog.sqlite3") as connection:
        for item in audit["items"]:
            row = connection.execute(
                "SELECT name,managing_body,status FROM qualification WHERE id=?",
                (item["id"],),
            ).fetchone()
            if row != (item["name"], item["issuer"], "등록완료"):
                raise ValueError(f"Current PQI identity mismatch: {item['id']}")
            if item["id"] in existing:
                counts["already_has_exact_note"] += 1
                continue
            if not item["source_url"]:
                counts["no_official_public_url"] += 1
                continue
            if item["page"] != page_by_url[item["source_url"]]:
                raise ValueError("Page audit mismatch")
            notes[item["id"]] = source_note(item, nile_ids, hospital_items)
            counts[notes[item["id"]]["kind"]] += 1
    if len(notes) != 85 or counts["already_has_exact_note"] != 6 or counts["no_official_public_url"] != 8:
        raise ValueError(f"Unexpected note coverage: {len(notes)}, {dict(counts)}")
    OUTPUT.write_text(json.dumps({
        "generated_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "source_audit": AUDIT.name,
        "meaning": "Official confirmation route and checked limitation, never an inferred exam date",
        "by_qualification": dict(sorted(notes.items())),
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    BUILD_AUDIT.write_text(json.dumps({
        "generated_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "source_audit_sha256": sha256(AUDIT.read_bytes()),
        "priority_roster": 151,
        "without_saved_future_date_in_prior_audit": 99,
        "exact_notes_added": len(notes),
        "counts": dict(sorted(counts.items())),
        "not_dates": True,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"exact_notes_added": len(notes), "counts": dict(counts)},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
