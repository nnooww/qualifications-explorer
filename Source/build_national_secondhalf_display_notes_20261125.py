"""Build careful display notes for 51 undated NP credentials in the second audit half.

The notes state only what the linked official page or law establishes. A
missing exact date must never be rendered as proof that no exam will occur.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parent
AUDIT = ROOT / "audit_national_second_half_sources_20261125.json"
OUTPUT = ROOT / "national_secondhalf_display_notes_20261125.json"

# Each value is a short user-facing status and a precise description of the
# checked source. Sources and per-credential IDs are inherited from AUDIT.
BY_STATUS = {
    "statutory_provider_selection_exam_no_future_day": (
        "다음 전형일 미공개",
        "법령상 국가검역검사기관의 장이 수산물검사관 전형시험을 시행합니다. 확인한 조문에는 다음 시험 날짜가 없으며, 수산물품질관리사 시험과는 다른 자격입니다.",
    ),
    "official_military_method_no_public_future_day": (
        "부대별 검정일 미공개",
        "현행 군인사법 시행규칙에서 해당 국방자격의 종목과 검정 체계를 확인했습니다. 이 법령에는 해당 종목의 다음 공개 검정 날짜가 없습니다.",
    ),
    "official_teacher_license_framework_no_future_day": (
        "자격검정 경로별 확인",
        "교원자격검정령에는 서류심사 방식의 무시험검정 경로가 명시되어 있습니다. 이 조문에는 해당 교원 자격의 다음 시험 날짜가 없으며, 다른 검정 경로의 가능성을 배제하지 않습니다.",
    ),
    "provider_overview_no_next_day": (
        "다음 시험일 미공개",
        "공식 자격검정 안내에는 정기 또는 수시 검정 방식이 설명되어 있지만, 확인한 페이지에는 개별 다음 시험 날짜가 없습니다.",
    ),
    "training_and_screening_no_common_exam": (
        "교육과 심사 일정 확인",
        "소관 부처 안내는 교육 이수와 결격사유 및 건강 확인 후 자격을 발급하는 절차를 설명합니다. 이 페이지에는 전국 공통 자격시험 날짜가 없습니다.",
    ),
    "training_and_recognition_no_common_exam": (
        "교육과 인정 절차 확인",
        "법령은 지정 교육 또는 수련과 시도지사의 자격 인정을 규정합니다. 확인한 조문에는 전국 공통 시험 날짜가 없습니다.",
    ),
    "credential_review_no_common_exam": (
        "자격 심사 방식",
        "공식 자격 안내는 학력과 경력 등의 요건을 서류로 심사하는 발급 방식을 설명합니다. 이 자료에는 공통 시험 날짜가 없습니다.",
    ),
    "designated_training_no_separate_national_exam": (
        "지정 수련기관 확인",
        "사회복지사업법은 사회복지사 1급 취득 후 지정기관 수련을 통해 이 영역별 자격을 부여한다고 규정합니다. 사회복지사 1급 국가시험 날짜를 이 자격의 시험일로 옮기지 않습니다.",
    ),
    "center_and_candidate_booking": (
        "시험장별 예약일 확인",
        "공식 예약 페이지에서 시험장과 면허 종류를 선택해야 가능한 날짜를 확인할 수 있습니다. 전국에 공통으로 적용할 한 날짜는 이 페이지에 없습니다.",
    ),
    "official_overview_no_next_date": (
        "다음 시행일 미공개",
        "공식 안내는 연간 시험 계획을 해당 연도 초에 공고한다고 설명합니다. 확인한 안내 페이지에는 이후 시험 날짜가 없습니다.",
    ),
    "training_and_review_no_common_exam": (
        "교육 이수와 자격 심사",
        "법령은 지정 교육과 자격 심사 절차를 규정합니다. 확인한 조문에는 전국 공통 시험 날짜가 없습니다.",
    ),
    "training_and_application_no_common_exam": (
        "수련 후 자격 신청",
        "국립정신건강센터의 공식 안내는 지정 수련 또는 해당 경력을 거친 뒤 자격을 신청하는 절차를 설명합니다. 이 페이지에는 공통 시험 날짜가 없습니다.",
    ),
    "statutory_eligibility_and_continuing_education": (
        "자격요건과 등록 확인",
        "법령은 관련 자격과 경력에 따른 종자관리사 등록 요건을 규정합니다. 공식 종자원 정기교육 공고는 기존 등록자 대상 교육으로 신규 자격시험일이 아닙니다.",
    ),
    "distinct_exam_qualification": (
        "주택관리사보와 구분",
        "연결된 Q-Net 시험은 주택관리사보 시험입니다. 주택관리사 자격에 그 시험 날짜를 그대로 표시하지 않습니다. 확인한 페이지에서 다음 날짜도 검증되지 않았습니다.",
    ),
    "training_and_credential_application_no_common_exam": (
        "양성과정과 발급 확인",
        "법령은 직업능력개발훈련교사 양성과정 이수 등 자격요건을 갖춘 뒤 자격증을 발급받도록 규정합니다. 과정별 평가는 있을 수 있지만 이 조문은 전국 공통 시험일을 정하지 않습니다.",
    ),
    "training_selection_not_common_exam": (
        "교육 대상자 선발 공고",
        "확인한 법무부 공고는 진술조력인 교육 대상자 선발 안내입니다. 해당 공고의 선발일을 공통 자격시험일로 표시하지 않습니다.",
    ),
    "credential_routes_and_course_assessment_no_common_day": (
        "분야별 과정 일정 확인",
        "공식 협회 안내에는 경력에 따른 자격 경로와 교육과정 수료 시의 검정이 있습니다. 분야와 과정에 따라 달라지므로 확인한 페이지에는 모든 등급에 공통인 다음 시험일이 없습니다.",
    ),
    "recognized_training_no_common_exam": (
        "인정 교육기관 일정 확인",
        "철도안전법 시행령은 인정된 교육기관의 교육훈련 수료를 자격요건으로 규정합니다. 확인한 조문에는 전국 공통 시험일이 없습니다.",
    ),
    "statutory_provider_exam_no_public_future_day_verified": (
        "다음 자격시험일 미공개",
        "축산법은 축산물품질평가원이 시행하는 자격시험 합격과 양성교육 이수를 요구합니다. 확인한 공식 자료에서 다음 자격시험일은 검증되지 않았으며 직원 채용시험 날짜를 대입하지 않습니다.",
    ),
    "institutional_application_no_common_exam": (
        "이수 기관 통해 신청",
        "국가평생교육진흥원 안내는 교육과 실습을 이수한 기관을 통한 자격증 신청 절차를 설명합니다. 이 페이지에는 공통 시험일이 없습니다.",
    ),
    "prerequisite_exam_schedule_empty": (
        "선행 시험 일정 미공개",
        "공식 한국수어 교육능력 검정시험 페이지에는 시험일정이 없다고 표시됩니다. 이 검정시험은 한국수어교원 자격 취득 경로 중 하나로, 두 자격의 일정을 혼동하지 않습니다.",
    ),
    "separate_prerequisite_exam_past": (
        "자격심사와 선행 시험 구분",
        "Q-Net의 한국어교육능력검정시험은 한국어교원 자격 취득의 한 경로에서 요구되는 별도 시험입니다. 지난 검정시험 날짜를 한국어교원 자격의 다음 시험일로 표시하지 않습니다.",
    ),
    "province_announced_exam_no_national_day": (
        "시도별 시험공고 확인",
        "약사법 시행령은 한약업사 시험을 시도지사가 시행하고 시험 30일 전 공고하도록 규정합니다. 이 조문에는 전국 공통 시험 날짜가 없습니다.",
    ),
    "future_date_not_announced_on_checked_page": (
        "시험일 추후 공지",
        "국시원 공식 일정 페이지는 시험일과 접수일 및 발표일을 추후 공지로 표시합니다. 정확한 날짜가 게시되기 전에는 다음 시험일을 확정할 수 없습니다.",
    ),
    "official_program_page_no_future_day": (
        "다음 시험일 미공개",
        "한국환경산업기술원 안내는 환경영향평가사의 필기와 면접 자격검정 절차를 설명합니다. 확인한 페이지에는 다음 시험 날짜가 없습니다.",
    ),
    "statutory_exam_notice_no_future_day_verified": (
        "다음 시험공고 대기",
        "농어촌정비법 시행령은 환지사 시험의 일시와 장소를 90일 전에 공고하도록 규정합니다. 확인한 법령에는 다음 시험 날짜가 없고 소관 부처 공고도 이번 확인에서 검증되지 않았습니다.",
    ),
}

# A dated source is described individually; the last observed date is not
# presented as the next exam date.
PAST_NOTICES = {
    "연구실안전관리사": ("2027년 시험일 미공개", "과학기술정보통신부의 2026년 결과 공고를 확인했습니다. 이 공고에는 다음 시험 날짜가 없습니다."),
    "위생사": ("2027년 시험일 미공개", "국시원에 표시된 2026년 시험일은 11월 21일로 지났습니다. 확인한 페이지에는 2027년 시험일이 없습니다."),
    "임상영양사": ("다음 시험일 미공개", "공식 2026년 시험 공고의 시험일은 4월 26일로 지났습니다. 확인한 공고에는 이후 시험 날짜가 없습니다."),
    "장제사": ("다음 시험일 미공개", "한국마사회 공식 검정 목록의 2026년 실기일은 10월 23일로 지났습니다. 확인한 목록에는 이후 시험일이 없습니다."),
    "재활승마지도사": ("다음 시험일 미공개", "한국마사회 공식 검정 목록의 2026년 실기기간은 10월 16일에 끝났습니다. 확인한 목록에는 이후 시험일이 없습니다."),
    "전문간호사": ("2027년 시험일 미공개", "대한간호협회 공식 일정의 2026년 1차와 2차 시험은 7월 5일과 8월 23일로 지났습니다. 확인한 공식 일정에는 2027년 시험일이 없습니다."),
    "행정사": ("2027년 시험일 미공개", "Q-Net 행정사 홈페이지는 2026년 제14회 시행계획을 안내합니다. 확인한 페이지에서는 2027년 시험일을 검증하지 못했습니다."),
    "화재조사관": ("다음 시험일 미공개", "소방청 공지에서 2026년 시험 결과 공고를 확인했습니다. 확인한 공지에는 다음 시험 날짜가 없습니다."),
}


def display_copy(row: dict) -> tuple[str, str]:
    if row["status"] == "last_published_exam_past":
        return PAST_NOTICES[row["name"]]
    return BY_STATUS[row["status"]]


def main() -> None:
    audit = json.loads(AUDIT.read_text(encoding="utf-8"))
    rows = audit["qualifications"]
    if len(rows) != 55 or audit["counts"]["with_saved_future_or_ongoing_exam"] != 4:
        raise ValueError("The reviewed second-half national audit changed")
    undated = [row for row in rows if row["status"] != "saved_future_or_ongoing_event"]
    if len(undated) != 51 or {row["name"] for row in undated if row["status"] == "last_published_exam_past"} != set(PAST_NOTICES):
        raise ValueError("The reviewed undated qualification set changed")
    notes = {}
    for row in undated:
        name = row["name"]
        label, note = display_copy(row)
        identifier = f"NP:{name}"
        if not row.get("checked_official_url") or identifier in notes:
            raise ValueError(f"Missing source or duplicate national qualification: {identifier}")
        if "·" in label + note:
            raise ValueError(f"Middle dot in user-facing copy: {identifier}")
        notes[identifier] = {
            "url": row["checked_official_url"],
            "label": "공식 출처",
            "kind": "official_notice",
            "note": note,
            "status_label": label,
        }
    counts = Counter(row["status"] for row in undated)
    report = {
        "schema_version": 1,
        "verified_at_kst": audit["checked_at_kst"],
        "scope": "National professional names 56-110, excluding four with saved dated future exams",
        "counts": {"total": len(notes), "saved_dated_excluded": 4,
                   "source_statuses": dict(sorted(counts.items()))},
        "by_qualification": notes,
        "display_rule": "Show a note only when no exact future exam date is available for the qualification. Notes describe the linked page, not all possible future notices.",
    }
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"total": len(notes), "saved_dated_excluded": 4,
                      "distinct_source_statuses": len(counts)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
