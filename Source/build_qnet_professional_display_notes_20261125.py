"""Build per-ID display notes from the pinned Q-Net professional audit.

No field in this artifact represents an exact future exam date. This is a
separate note layer for the app until Q-Net publishes a dated schedule.
"""

from __future__ import annotations

import json
import hashlib
from collections import Counter
from pathlib import Path

from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
AUDIT = ROOT / "audit_qnet_professional_home_20261125.json"
OUTPUT = ROOT / "qnet_professional_display_notes_20261125.json"
PREPLAN_HWP = ROOT / "raw/qnet_professional_2027_preplan_20261128.hwp"
PREPLAN_HTML = ROOT / "raw/qnet_professional_2027_preplan_20261128.html"
PREPLAN_HWP_SHA = "3f4bc4568589e5677c73a973b81dfb4d43abd3861136dba3ac2b6d7a435e57cf"
PREPLAN_HTML_SHA = "4207667e3ad417cf88cf157015c709a260beb0bcd0e6f8d0883287ddf69e60af"
PREPLAN_NOTICE = "https://www.q-net.or.kr/man004.do?ARTL_SEQ=5282729&BOARD_ID=Q001&gSite=L&id=man00402"
NONEXAM_AUDIT = ROOT / "audit_qnet_professional_nonexam_2027.json"


def note_for(row: dict) -> dict:
    status = row["status"]
    if status == "2027_preliminary_april_mid_no_exact_day":
        window = "2027년 4월 중순 예정"
    elif status == "2027_preliminary_late_june_early_july_no_exact_day":
        window = "2027년 6월 말~7월 초 예정"
    else:
        window = None
    if window:
        return {
            "url": row["additional_official_notice"],
            "label": "공식 출처",
            "kind": "preliminary_window",
            "status_label": window,
            "note": "Q-Net 공식 사전 안내 기준입니다. 정확한 시험일과 원서접수일은 아직 공고되지 않았습니다.",
        }
    if status == "first_grade_written_past_group_interview_other_grades":
        return {
            "url": row["additional_official_rule"],
            "label": "공식 출처",
            "kind": "official_notice",
            "status_label": "1급 다음 필기일 미공개",
            "note": "법령상 청소년지도사 1급은 필기시험 대상입니다. Q-Net 종목 홈페이지의 2026년 12월 면접은 다른 등급의 시험 단계이므로 1급 일정으로 표시하지 않습니다. 다음 1급 필기일은 아직 확인되지 않았습니다.",
        }
    if status != "latest_qnet_home_exam_past_2027_exact_day_unannounced":
        raise ValueError(f"Unexpected audit status for {row['id']}: {status}")
    return {
        "url": row["checked_official_url"],
        "label": "공식 출처",
        "kind": "official_notice",
        "status_label": "다음 시험일 미공개",
        "note": "현재 Q-Net 종목 홈페이지에 표시된 시험일은 모두 지났습니다. 이후 회차의 정확한 시험일은 이 공식 페이지에서 확인되지 않았습니다.",
    }


def main() -> None:
    audit = json.loads(AUDIT.read_text(encoding="utf-8"))
    rows = audit["qualifications"]
    if len(rows) != 85 or audit["counts"]["preliminary_2027_month_only"] != 24:
        raise ValueError("The reviewed Q-Net professional audit changed")
    notes = {row["id"]: note_for(row) for row in rows}
    if len(notes) != 85:
        raise ValueError("Duplicate qualification ID in Q-Net display notes")
    if hashlib.sha256(PREPLAN_HWP.read_bytes()).hexdigest() != PREPLAN_HWP_SHA:
        raise ValueError("Reviewed Q-Net professional HWP changed")
    html = PREPLAN_HTML.read_bytes()
    if hashlib.sha256(html).hexdigest() != PREPLAN_HTML_SHA:
        raise ValueError("Reviewed Q-Net professional HTML conversion changed")
    preplan_text = BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
    if "소방안전교육사, 호텔경영사는 격년 시행 자격으로 2027년 미시행" not in preplan_text:
        raise ValueError("Q-Net 2027 non-exam statement changed")
    nonexam_ids = {"NP:소방안전교육사": "소방안전교육사", "NP:호텔경영사": "호텔경영사"}
    for identifier, name in nonexam_ids.items():
        notes[identifier] = {
            "url": PREPLAN_NOTICE,
            "label": "공식 출처",
            "kind": "official_notice",
            "status_label": "2027년 미시행",
            "note": (
                f"Q-Net 2027년도 국가전문자격시험 시행일정 사전공고에서 {name}는 "
                "격년 시행 자격으로 2027년 시험을 시행하지 않는다고 명시했습니다. "
                "이후 회차의 정확한 시험일은 아직 발표되지 않았습니다."
            ),
        }
    if len(notes) != 86:
        raise ValueError("Q-Net 2027 non-exam note merged into an unexpected ID set")
    for identifier, note in notes.items():
        if not note["url"] or note["label"] != "공식 출처":
            raise ValueError(f"Incomplete Q-Net display note: {identifier}")
        if (note["kind"] == "preliminary_window") != (identifier.startswith("QN:S:")
                                                      and "국가유산수리기능자" in
                                                      next(row["name"] for row in rows if row["id"] == identifier)):
            raise ValueError(f"Inconsistent preliminary flag: {identifier}")
        if "exam_start" in note or "exam_date" in note:
            raise ValueError(f"Exact exam-date field is prohibited: {identifier}")
    kinds = Counter("2027_not_held" if identifier in nonexam_ids
                    else "month_only_preliminary" if note["kind"] == "preliminary_window"
                    else "first_grade_phase_caveat" if identifier == "QN:S:9750"
                    else "exact_next_day_unannounced"
                    for identifier, note in notes.items())
    report = {
        "schema_version": 1,
        "verified_at_kst": "2026-11-28",
        "scope": "85 earlier Q-Net source notes plus the 2027 non-exam notice for two qualifications (one note updated)",
        "counts": {"total": len(notes), **kinds},
        "by_qualification": notes,
        "2027_nonexam_official_notice": PREPLAN_NOTICE,
        "2027_nonexam_hwp_sha256": PREPLAN_HWP_SHA,
        "display_rule": "Use this note only while no exact future exam event exists for the ID. Do not parse planned_window_text into an exact exam date.",
    }
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    NONEXAM_AUDIT.write_text(json.dumps({
        "official_notice": PREPLAN_NOTICE,
        "hwp_sha256": PREPLAN_HWP_SHA,
        "statement": "소방안전교육사, 호텔경영사는 격년 시행 자격으로 2027년 미시행",
        "by_qualification": {identifier: notes[identifier] for identifier in nonexam_ids},
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()
