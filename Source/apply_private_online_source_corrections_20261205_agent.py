"""Correct three exact-registration source cards without creating date events."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import pathlib


ROOT = pathlib.Path(__file__).resolve().parent
AUDITS = (
    ROOT / "audit_private_fourth10_20261205_agent.json",
    ROOT / "audit_private_fifth10_20261205_agent.json",
)
TARGET = ROOT / "private_high_annual_schedule_sources_20261128.json"
TARGETS = {
    "P:2016-003204": {
        "label": "발급기관의 아동청소년심리상담사 온라인 시험 안내",
        "status_label": "개인별 온라인 시험",
        "note": "한국자격검정진흥원 과정 안내가 등록번호 2016-003204와 온라인 시험을 명시합니다. 수강 후 개인별로 응시하며, 공통 시험일이나 향후 합격 발표일은 공개되지 않았습니다. 실제 응시 시점은 발급기관 과정에서 확인해 주세요.",
    },
    "P:2019-002049": {
        "label": "발급기관의 인지행동심리상담사 온라인 시험 안내",
        "status_label": "개인별 온라인 시험",
        "note": "한국자격검정진흥원 과정 안내가 등록번호 2019-002049와 온라인 시험을 명시합니다. 수강 후 개인별로 응시하며, 공통 시험일이나 향후 합격 발표일은 공개되지 않았습니다. 실제 응시 시점은 발급기관 과정에서 확인해 주세요.",
    },
    "P:2017-003360": {
        "label": "교육 운영기관의 병원진료접수매니저 온라인 시험 안내",
        "status_label": "과정별 온라인 시험",
        "note": "교육 운영기관은 등록번호 2017-003360과 발급기관 한국병원코디네이터협회를 명시하고, 수강 후 온라인 시험을 안내합니다. 발급기관이 공통 시험일이나 향후 합격 발표일을 공고한 근거는 확인되지 않았습니다. 이 과정의 수강 및 응시 가능 시점은 교육 운영기관에서 확인해 주세요.",
    },
    "P:2017-001042": {
        "label": "교육 운영기관의 병원코디네이터 온라인 시험 안내",
        "status_label": "과정별 온라인 시험",
        "note": "교육 운영기관은 등록번호 2017-001042와 발급기관 한국병원코디네이터협회를 명시하고, 수강 후 온라인 시험을 안내합니다. 발급기관이 공통 시험일이나 향후 합격 발표일을 공고한 근거는 확인되지 않았습니다. 이 과정의 수강 및 응시 가능 시점은 교육 운영기관에서 확인해 주세요.",
    },
}


def main() -> None:
    checked = {
        entry["qualification_id"]: entry
        for audit_file in AUDITS
        for entry in json.loads(audit_file.read_text(encoding="utf-8"))["checked"]
    }
    data = json.loads(TARGET.read_text(encoding="utf-8"))
    sources = data["by_qualification"]
    for qualification_id, labels in TARGETS.items():
        evidence = checked[qualification_id]
        assert evidence["catalog_future_events"] == 0
        source = evidence.get("issuer_source") or evidence.get("operator_source")
        assert source and source["registration_matched"] and source["issuer_name_matched"]
        assert source["online_exam_stated"] and not source.get("future_calendar_date_present", False)
        path = ROOT / source["raw_path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == source["sha256"]
        assert qualification_id in sources
        sources[qualification_id] = {
            "url": source["url"],
            "label": labels["label"],
            "kind": "official_course_online_exam",
            "status_label": labels["status_label"],
            "note": labels["note"],
        }
    data["updated_at_kst"] = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds")
    TARGET.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"modified": str(TARGET), "identifiers": list(TARGETS)}, ensure_ascii=True))


if __name__ == "__main__":
    main()
