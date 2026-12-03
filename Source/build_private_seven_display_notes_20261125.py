"""Build conservative official-source notes for seven current private issuers."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "private_seven_display_notes_20261125.json"
PQI_SOURCE = ROOT / "raw/pqi_current_20261125.json"
PQI_TRAINING = ROOT / "audit_private_seven_course_matches_20261125.json"
KOVEA_COURSES = ROOT / "audit_private_seven_kovea_courses_20261125.json"
ISSUERS = (
    "한국직업능력진흥원 주식회사", "한국직업평가진흥협회",
    "국제능력교육원주식회사", "한국인재교육진흥원",
    "한국지식자원개발원 주식회사", "한국강사지도자협회", "명지대학교",
)


def official_codes(path: str, expected_hash: str) -> set[str]:
    raw = (ROOT / path).read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_hash:
        raise ValueError(f"Pinned issuer page changed: {path}")
    text = BeautifulSoup(raw, "html.parser").get_text(" ", strip=True)
    return set(re.findall(r"20\d\d-\d{4,6}", text))


def main() -> None:
    pqi = json.loads(PQI_SOURCE.read_text(encoding="utf-8"))
    detail_by_code = {entry["registration_number"]: entry["pqi_detail_id"]
                      for entry in pqi["records"] if entry.get("pqi_detail_id")}
    with sqlite3.connect(ROOT / "catalog.sqlite3") as connection:
        current = connection.execute(
            "SELECT id,name,managing_body,registration_number FROM qualification "
            "WHERE family='private' AND status='등록완료' AND managing_body IN (" +
            ",".join("?" * len(ISSUERS)) + ")", ISSUERS,
        ).fetchall()
    if len(current) != 755:
        raise ValueError(f"Current seven-issuer catalog changed: {len(current)}")
    by_id = {}
    by_code = {}
    issuer_by_id = {}
    for qid, name, issuer, code in current:
        detail = detail_by_code.get(code)
        if not detail:
            raise ValueError(f"Missing official PQI detail id: {code}")
        pq_url = f"https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?searchQulId={detail}"
        issuer_by_id[qid] = issuer
        by_code[code] = qid
        note = "PQI 등록정보에 해당 등록번호와 발급기관이 확인됩니다. 시험일은 발급기관의 종목별 공고에서 확인해야 합니다."
        label = "시험일 별도 확인"
        kind = "pqi_registration"
        if issuer == "한국인재교육진흥원":
            note = ("PQI에서 같은 기관명이 서로 다른 연락처와 주소로 나타납니다. 이 등록번호의 기관정보를 "
                    "확인한 뒤 해당 기관에 시험일을 문의해야 합니다.")
            label = "동명 기관 구분 필요"
        elif issuer == "한국지식자원개발원 주식회사":
            note = ("이 등록번호의 발급기관은 PQI에서 확인됩니다. 기관이 기재한 Band 주소는 "
                    "공개 접근에서 로딩 화면만 보여 시험일을 확인할 수 없습니다.")
            label = "기관 페이지 접근 제한"
            kind = "provider_access_limited"
        elif issuer == "한국강사지도자협회":
            note = ("이 등록번호의 발급기관은 PQI에서 확인됩니다. PQI 기관정보에 홈페이지가 "
                    "기재되지 않아 시험일은 기관에 직접 확인해야 합니다.")
            label = "기관 홈페이지 미등록"
        elif issuer == "명지대학교":
            note = ("이 등록번호의 발급기관은 PQI에서 확인됩니다. 대학 내 여러 교육과정이 "
                    "서로 다른 일정으로 운영되어 해당 종목의 시험 공고를 별도 확인해야 합니다.")
        by_id[qid] = {"url": pq_url, "label": "공식 출처", "kind": kind,
                      "note": note, "status_label": label}

    iaedi_codes = official_codes(
        "raw/private_seven_iaedi_qualifications_20261125.html",
        "735cb8097105dd3f8383b12b6db618eb7542cde3fef3bd24091b7cc935a85904")
    for code in iaedi_codes:
        qid = by_code.get(code)
        if qid and issuer_by_id[qid] == "국제능력교육원주식회사":
            by_id[qid] = {
                "url": "http://iaedi.or.kr/자격증리스트/", "label": "공식 출처",
                "kind": "official_registered_list",
                "note": "기관의 자격증 목록에 이 등록번호가 기재되어 있습니다. 목록에 향후 검정일은 없으며 개별 일정은 기관에 확인해야 합니다.",
                "status_label": "기관 목록 확인",
            }

    mju_codes = official_codes(
        "raw/private_seven_mju_ice_qualifications_20261125.html",
        "e4733db327c5dbb3f77d30452a83a992f5bdd6cbc3a5d6d28dc35f313c5662de")
    calendar_raw = (ROOT / "raw/private_seven_mju_ice_calendar_20261125.html").read_bytes()
    if hashlib.sha256(calendar_raw).hexdigest() != "3c4af7e8d76e24cce4e49e3dd7d185728e83eb3bafd20aac4cd1fedca053f9c8":
        raise ValueError("Pinned MJU future-education calendar changed")
    calendar_text = BeautifulSoup(calendar_raw, "html.parser").get_text(" ", strip=True)
    if "2026.12.19(토)" not in calendar_text or "민간자격증 시험" not in calendar_text:
        raise ValueError("MJU common exam date missing")
    for code in mju_codes:
        qid = by_code.get(code)
        if qid and issuer_by_id[qid] == "명지대학교":
            by_id[qid] = {
                "url": "https://ice2.mju.ac.kr/ice1/7612/subview.do", "label": "공식 출처",
                "kind": "institution_exam_calendar_unconfirmed",
                "note": ("명지대 미래교육원 공통 학사일정에는 2026년 12월 19일 민간자격 시험이 있습니다. "
                         "이 등록번호의 종목이 해당 회차에 시행되는지는 공고로 확인되지 않았습니다."),
                "status_label": "기관 공통 일정",
            }

    training = json.loads(PQI_TRAINING.read_text(encoding="utf-8"))
    for item in training["exact_registration_matches"]:
        code = item["registration_number"]
        qid = by_code.get(code)
        if not qid or issuer_by_id[qid] != "한국직업능력진흥원 주식회사":
            continue
        raw = (ROOT / item["raw_path"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != item["sha256"]:
            raise ValueError(f"Training page hash mismatch: {code}")
        text = BeautifulSoup(raw, "html.parser").get_text(" ", strip=True)
        if code not in text or not item["on_demand_phrase"]:
            continue
        by_id[qid] = {
            "url": item["url"], "label": "공식 출처", "kind": "official_course_online_exam",
            "note": ("등록번호가 일치하는 공식 교육과정은 만 19세 이상 응시와 진도율 60% 이상에서 "
                     "온라인 시험 응시를 안내합니다. 수강기간은 시험일이 아니며 고정 시험일은 공지되지 않았습니다."),
            "status_label": "수강 후 온라인 시험",
        }

    kovea = json.loads(KOVEA_COURSES.read_text(encoding="utf-8"))
    for item in kovea["courses"]:
        code = item["registration_number"]
        qid = by_code.get(code)
        if not qid or issuer_by_id[qid] != "한국직업평가진흥협회":
            continue
        if not (item.get("registration_on_page") and item.get("issuer_on_page")
                and item.get("online_exam_on_page")):
            continue
        raw = (ROOT / item["raw_path"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != item["sha256"]:
            raise ValueError(f"Ko-VEA page hash mismatch: {code}")
        by_id[qid] = {
            "url": item["url"], "label": "공식 출처", "kind": "official_course_online_exam",
            "note": ("등록번호와 발급기관이 일치하는 과정은 온라인 시험 합격 뒤 자격증 발급을 "
                     "안내합니다. 수강신청 기간은 시험일이 아니며 확정 시험일은 공지되지 않았습니다."),
            "status_label": "온라인 시험 안내",
        }

    mju_event = json.loads((ROOT / "audit_private_seven_mju_realestate_20261125.json").read_text(encoding="utf-8"))
    if not mju_event["applied"] or mju_event["event"]["qualification_id"] != "P:2026-000888":
        raise ValueError("MJU exact future exam was not applied")
    by_id["P:2026-000888"] = {
        "url": "https://gsre.mju.ac.kr/gsre/12540/subview.do", "label": "공식 출처",
        "kind": "official_exact_exam",
        "note": ("부동산자산관리플래너 필기시험은 2027년 1월 16일입니다. "
                 "접수는 2026년 11월 16일부터 30일까지이며 명지대 부동산학 석사·박사과정 수료(예정)자 등이 대상입니다."),
        "status_label": "2027년 1월 16일 필기",
    }

    if len(by_id) != len(current):
        raise ValueError("Missing seven-issuer notes")
    counts_by_issuer = defaultdict(Counter)
    for qid, note in by_id.items():
        counts_by_issuer[issuer_by_id[qid]][note["kind"]] += 1
    report = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "scope": "Seven exact current PQI issuer names, 755 registrations",
        "by_qualification": dict(sorted(by_id.items())),
        "summary_by_issuer": {issuer: dict(counts_by_issuer[issuer]) for issuer in ISSUERS},
        "future_exact_exam_count": 1,
        "method": ("Direct PQI registry link for every current registration; richer guidance only "
                   "where exact registration is present on the issuer's page. Course periods and "
                   "institution-wide dates without credential-level confirmation are not imported."),
    }
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"notes": len(by_id), "issuer_counts": report["summary_by_issuer"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
