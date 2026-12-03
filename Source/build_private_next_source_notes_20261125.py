"""Attach exact PQI detail links and cautious issuer hints for five issuers."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent
AUDIT = ROOT / "audit_private_next_pqi_20261125.json"
TARGET = ROOT / "private_next_schedule_sources_20261125.json"
PQI_LIST = "https://www.pqi.or.kr/inf/qul/infQulList.do"
CAEA_NOTICE = "https://www.caeaedu.or.kr/caea/bbs/board.php?bo_table=notice"

ISSUER_HINTS = {
    "한국자격인증교육원": {
        "url": PQI_LIST, "label": "PQI 공식 등록 목록",
        "kind": "registration_record", "status_label": "기관 공고 확인 필요",
        "note": "이 기관의 PQI 등록정보에는 홈페이지가 입력되지 않았습니다. 등록번호별 검정시행일정란도 공란입니다. 이는 시험이 없다는 뜻이 아니므로 발급기관이나 운영 교육원의 종목별 공고를 확인해야 합니다.",
    },
    "창의와인성 사회적협동조합": {
        "url": PQI_LIST, "label": "PQI 공식 등록 목록",
        "kind": "registration_record", "status_label": "기관 공고 확인 필요",
        "note": "등록번호별 PQI 검정시행일정란은 공란입니다. PQI에 적힌 기관 홈페이지는 이번 확인에서 연결되지 않았습니다. 시험이 없다는 뜻은 아니며 발급기관의 종목별 공고를 별도로 확인해야 합니다.",
    },
    "한국산업자격협회(KLA)": {
        "url": PQI_LIST, "label": "PQI 공식 등록 목록",
        "kind": "registration_record", "status_label": "기관 공고 확인 필요",
        "note": "이 기관의 PQI 등록정보에는 홈페이지가 입력되지 않았고 등록번호별 검정시행일정란도 공란입니다. 일부 교육기관에서 별도로 검정을 운영하므로 해당 자격의 접수 및 평가일을 발급기관이나 운영 교육원에서 확인해야 합니다.",
    },
    "사단법인국제민간자격전문협회": {
        "url": PQI_LIST, "label": "PQI 공식 등록 목록",
        "kind": "registration_record", "status_label": "기관 공고 확인 필요",
        "note": "등록번호별 PQI 검정시행일정란은 공란입니다. PQI에 적힌 협회 홈페이지는 이번 확인에서 404 오류로 열리지 않았습니다. 시험 미시행으로 단정하지 않고 협회의 종목별 공고를 따로 확인해야 합니다.",
    },
    "(사)한국능력교육개발원": {
        "url": CAEA_NOTICE, "label": "한국능력교육개발원 공지",
        "kind": "issuer_home", "status_label": "종목별 일정 확인 필요",
        "note": "발급기관의 공개 공지와 PQI 등록번호별 일정란에서 이 종목의 미래 시험일을 확인하지 못했습니다. 커피바리스타는 별도 검정 사이트에서 일정이 게시되지만 다른 자격에 이를 적용할 수는 없습니다.",
    },
}


def main() -> None:
    data = json.loads(AUDIT.read_text(encoding="utf-8"))
    items = data["items"]
    if len(items) != 474 or len({item["id"] for item in items}) != 474:
        raise ValueError("Expected 474 distinct registrations")
    counts = Counter(item["status"] for item in items)
    if counts != {"pqi_schedule_field_empty": 473,
                  "pqi_schedule_field_present": 1}:
        raise ValueError(f"PQI schedule-field results changed: {counts}")
    coffee = [item for item in items if item["status"] == "pqi_schedule_field_present"]
    if len(coffee) != 1 or coffee[0]["id"] != "P:2008-0125" or "caea.or.kr" not in str(coffee[0]["schedule_links"]):
        raise ValueError("One PQI schedule link no longer points to coffee test site")
    by_qualification = {}
    for item in items:
        if item["issuer"] == "(사)한국능력교육개발원":
            continue
        if item["status"] != "pqi_schedule_field_empty":
            raise ValueError(f"Unexpected schedule field: {item['id']}")
        hint = ISSUER_HINTS[item["issuer"]]
        by_qualification[item["id"]] = {
            **hint,
            "url": item["pqi_url"],
            "label": "이 자격의 PQI 공식 등록정보",
        }
    by_qualification["P:2008-0125"] = {
        "url": "https://www.caea.or.kr/pc/index.html",
        "label": "커피바리스타 1급, 2급 공식 검정일정",
        "kind": "course_schedule",
        "status_label": "등급별 공식 일정 확인",
        "note": "한국능력교육개발원 홈페이지와 이 자격의 PQI 검정시행일정란은 커피 검정 사이트로 연결됩니다. 1급, 2급 필기 연간계획과 지역별 실기 일정은 각각 확인해야 하며, 공개되지 않은 향후 실기일은 추정하지 않습니다.",
    }
    result = {
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "scope": "473 empty PQI schedule fields and one coffee-test-site link, across 474 current registrations. A blank field does not prove no exam.",
        "source_audit": AUDIT.name,
        "source_audit_sha256": hashlib.sha256(AUDIT.read_bytes()).hexdigest(),
        "by_private_issuer": ISSUER_HINTS,
        "by_qualification": by_qualification,
    }
    TARGET.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"issuer_hints": len(ISSUER_HINTS),
                      "exact_qualification_hints": len(by_qualification),
                      "source_kind": "official PQI detail or issuer notice"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
