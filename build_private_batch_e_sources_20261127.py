"""Build per-registration source notes from the archived batch E PQI audit.

Issuer notices, course periods and recurring patterns are not dated exam events.
The two dated Dongguk/KauCE exams are imported separately with an exact-name
and raw-page-hash check in import_kauce_dongguk_53rd_2027.py.
"""

from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent
AUDIT = ROOT / "audit_private_batch_e_20261127.json"
OUTPUT = ROOT / "private_batch_e_schedule_sources_20261125.json"


def build() -> dict:
    audit = json.loads(AUDIT.read_text(encoding="utf-8"))
    if audit["qualifications_checked"] != 330:
        raise ValueError("Batch E qualification count changed; review before publishing")
    if any(item["status"] == "pqi_detail_check_failed" for item in audit["items"]):
        raise ValueError("A PQI detail could not be checked; review before publishing")

    by_issuer = {
        "한국생산성본부": {
            "url": "https://license.kpc.or.kr/nasec/rceptexmncnfirm/selectExprschdul.do?year=2027",
            "label": "한국생산성본부 2027 자격시험 일정",
            "kind": "issuer_calendar",
            "status_label": "종목별 일정 확인",
            "note": "한국생산성본부의 2027년 공식 시험표는 ITQ, GTQ, ERP 등 명시된 15개 등록 자격에 한해 날짜를 제공합니다. 그 밖의 자격은 이 표의 날짜를 적용할 수 없으므로 발급기관의 해당 종목 공고를 확인해야 합니다.",
        },
        "한국전문상담학회": {
            "url": "http://www.kecaa.com/bbs/board.php?bo_table=community01&wr_id=310",
            "label": "한국전문상담학회 검정 운영 공지",
            "kind": "issuer_notice",
            "status_label": "지부별 일정 확인",
            "note": "학회는 자격시험을 각 지부에서 주관한다고 공지했습니다. 이 공지는 향후 종목별 시험 날짜를 제시하지 않습니다. 자격명과 등록번호를 기준으로 해당 지부의 공고를 확인해야 합니다.",
        },
        "사단법인한국대학평생교육원협의회": {
            "url": "https://www.kauce.or.kr/home/kor/notice/bulletin_view.aspx?BulletinUID=54575dbe-a1fb-4fbe-b044-ee5ae9f6e08e&BillboardUID=0a08c73c-0cd0-4434-8e87-bbd969098183",
            "label": "한국대학평생교육원협의회 제53회 시험 공고",
            "kind": "issuer_notice",
            "status_label": "회원교별 종목 확인",
            "note": "제53회 공고의 공통 시험일은 2027년 1월 5일이지만 이 자격의 응시 가능 여부는 회원교별 모집 종목으로 확인해야 합니다. 현재 동국대학교 공고에서 확인한 명상심리지도사와 풍수인테리어지도사 두 종목에만 날짜를 연결했습니다.",
        },
        "(주)학지사에듀": {
            "url": "https://counpia.com/custom/news.html",
            "label": "학지사에듀 카운피아 공식 안내",
            "kind": "issuer_home",
            "status_label": "과정별 시험 확인",
            "note": "카운피아의 자격시험 안내는 과정마다 응시 조건과 방식이 다릅니다. 일부 과정은 매월 마지막 주 시험이라고 안내하지만 이 자격의 정확한 다음 시험일로 일괄 적용할 수 없습니다. 해당 과정의 공식 안내를 확인해야 합니다.",
        },
        "(재)국제평생교육개발원": {
            "url": "https://ilec1004.co.kr/21",
            "label": "국제평생교육개발원 공식 공지",
            "kind": "issuer_home",
            "status_label": "기관 일정 확인",
            "note": "재단 공식 사이트의 공개 공지에서 이 등록번호의 향후 시험일을 확인하지 못했습니다. 등록번호와 자격명을 알려 발급기관에 응시 일정과 방법을 확인해야 합니다.",
        },
    }

    by_qualification = {}
    for item in audit["items"]:
        if item["status"] == "pqi_schedule_field_empty":
            detail = "PQI 검정시행일정 칸에는 날짜가 없습니다."
        elif item["status"] == "pqi_schedule_site_link_only":
            detail = "PQI 검정시행일정 칸에는 기관 사이트 링크만 있고 날짜가 없습니다."
        elif item["status"] == "pqi_schedule_text_review_needed":
            detail = "PQI 검정시행일정 칸의 기관 안내만으로 다음 확정 시험일을 특정할 수 없습니다."
        elif item["status"] == "pqi_past_2026_attachment_only":
            detail = "PQI 검정시행일정 칸에는 2026년 ERP 시행공고 첨부만 있어 다음 확정 시험일의 근거로 사용하지 않았습니다."
        else:
            raise ValueError(f"Unknown PQI audit status: {item['status']}")
        by_qualification[item["id"]] = {
            "url": item["pqi_url"],
            "label": "PQI 등록번호별 공식 정보",
            "kind": "pqi_registration",
            "status_label": "기관 공고 확인",
            "note": f"PQI에서 이 자격의 명칭, 등록번호와 발급기관을 대조했습니다. {detail} 발급기관의 이 자격 공고에서 응시 가능 날짜를 확인해야 합니다.",
        }

    for identifier, url, name in (
        ("P:2016-005959", "https://counpia.com/ncs/main_lecture.html?course_id=1742880408475", "MLST학습상담전문가"),
        ("P:2020-001505", "https://counpia.com/ncs/main_lecture.html?course_id=1591318023628", "Holland진로상담전문가"),
    ):
        if identifier not in by_qualification:
            raise ValueError(f"Missing Counpia registration: {identifier}")
        by_qualification[identifier] = {
            "url": url,
            "label": "학지사에듀 자격시험 과정 안내",
            "kind": "issuer_course_guide",
            "status_label": "월별 시험일 확인",
            "note": f"학지사에듀의 {name} 온라인 평가 안내에는 매월 마지막 주에 7일 이내 응시한다고 적혀 있습니다. 정확한 이번 달 시험 개시일과 개인 응시 가능 기간은 공지에 없으므로 신청 후 기관 안내에서 확인해야 합니다.",
        }

    for identifier in ("P:2013-2064", "P:2014-5742"):
        if identifier not in by_qualification:
            raise ValueError(f"Missing KauCE registration: {identifier}")
        by_qualification[identifier] = {
            "url": "https://edulife.dongguk.edu/ngrade/site/article/24/detail/115403",
            "label": "동국대학교 제53회 응시 종목 안내",
            "kind": "issuer_member_school_notice",
            "status_label": "회원교 응시 조건 확인",
            "note": "동국대학교 공고가 이 자격을 제53회 시험 종목으로 명시했습니다. 2027년 1월 5일 19시 시험이며, 해당 교육과정 수료 등 공고의 응시 조건을 확인해야 합니다.",
        }

    result = {
        "checked_at_kst": audit["checked_at_kst"],
        "scope": "Five private issuers, 330 current exact PQI registrations. Issuer or course notices without a credential-specific dated exam are guidance, not exam events.",
        "by_private_issuer": by_issuer,
        "by_qualification": by_qualification,
    }
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


if __name__ == "__main__":
    result = build()
    print(json.dumps({"issuers": len(result["by_private_issuer"]), "qualifications": len(result["by_qualification"])}, ensure_ascii=False))
