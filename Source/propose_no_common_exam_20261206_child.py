"""Build a reviewable patch for audited qualifications without a common exam.

This script only reads the shared files and writes a standalone patch. It does
not change the server, notes, database, or deployed checkout.
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parent
AUDIT = ROOT / "audit_sixth_ten_national_public_2027_recheck_20261206_agent.json"
FIRST_NOTES = "non_qnet_schedule_sources_firsthalf_20261125.json"
SECOND_NOTES = "national_secondhalf_display_notes_20261125.json"
TARGET_FILES = ("web/server.py", "web/public/app.js", FIRST_NOTES, SECOND_NOTES)


def replace_once(content: str, old: str, new: str, file: str) -> str:
    count = content.count(old)
    if count != 1:
        raise AssertionError(f"{file}: expected one occurrence, found {count}: {old[:70]!r}")
    return content.replace(old, new, 1)


def audited_ids() -> tuple[str, ...]:
    audit = json.loads(AUDIT.read_text(encoding="utf-8"))
    targets = tuple(
        target["qualification_id"] for target in audit["targets"]
        if target["recommended_ui_status"] == "공통 시험일 없음"
    )
    if len(targets) != 8 or len(set(targets)) != 8:
        raise AssertionError("Expected exactly eight distinct audited non-exam qualifications")
    return targets


def change_server(content: str, ids: tuple[str, ...]) -> str:
    file = "web/server.py"
    constant = (
        "NO_COMMON_EXAM_QUALIFICATIONS = frozenset({\n"
        + "".join(f'    "{identifier}",\n' for identifier in ids)
        + "})\n\n\n"
    )
    content = replace_once(content, "PERSONAL_EXAM_SOURCE_KINDS = frozenset({\n",
                           constant + "PERSONAL_EXAM_SOURCE_KINDS = frozenset({\n", file)
    content = replace_once(
        content,
        '    if has_next_exam:\n        return "dated"\n',
        '    if has_next_exam:\n        return "dated"\n'
        '    if (qualification_id in NO_COMMON_EXAM_QUALIFICATIONS\n'
        '            and exact_source.get("kind") == "no_common_exam"\n'
        '            and exact_source.get("url") and exact_source.get("note")):\n'
        '        return "no_common_exam"\n',
        file,
    )
    return content


def change_app(content: str) -> str:
    file = "web/public/app.js"
    edits = (
        (
            "    on_demand_exam: ['개인별 시험 안내', '기관의 공식 안내에서 응시 방식을 확인해 주세요.'],\n",
            "    no_common_exam: ['공통 시험일 없음', '공식 취득 절차를 확인해 주세요.'],\n"
            "    on_demand_exam: ['개인별 시험 안내', '기관의 공식 안내에서 응시 방식을 확인해 주세요.'],\n",
        ),
        (
            "    : specialStatus || calendarStatus || (lookup.date_state === 'checked_no_date' ? '일정 공개 안됨'\n",
            "    : specialStatus || calendarStatus || (lookup.date_state === 'no_common_exam' ? '공통 시험일 없음'\n"
            "      : lookup.date_state === 'checked_no_date' ? '일정 공개 안됨'\n",
        ),
        (
            "    on_demand_exam: '시험 방식',\n",
            "    no_common_exam: '취득 절차',\n"
            "    on_demand_exam: '시험 방식',\n",
        ),
        (
            "  const statusLabel = dateState === 'checked_no_date'\n",
            "  const statusLabel = dateState === 'no_common_exam' ? '공통 시험일 없음'\n"
            "    : dateState === 'checked_no_date'\n",
        ),
        (
            "        : dateState === 'checked_no_date' || calendarStatus ? statusLabel : '아직 확인 못함';\n",
            "        : dateState === 'no_common_exam' ? statusLabel\n"
            "        : dateState === 'checked_no_date' || calendarStatus ? statusLabel : '아직 확인 못함';\n",
        ),
        (
            "    : hasNextExam ? ''\n    : dateState === 'rolling' ? '공식 접수 화면에서 시험장별 날짜 확인'\n",
            "    : hasNextExam ? ''\n"
            "    : dateState === 'no_common_exam' ? '공식 출처에서 취득 요건 확인'\n"
            "    : dateState === 'rolling' ? '공식 접수 화면에서 시험장별 날짜 확인'\n",
        ),
        (
            "  const noNextTitle = dateState === 'rolling' ? (q.schedule_lookup?.status_label || '상시검정')\n",
            "  const noNextTitle = dateState === 'no_common_exam' ? '공통 시험일 없음'\n"
            "    : dateState === 'rolling' ? (q.schedule_lookup?.status_label || '상시검정')\n",
        ),
        (
            "  const noNextExplanation = dateState === 'rolling'\n",
            "  const noNextExplanation = dateState === 'no_common_exam'\n"
            "    ? '공식 출처에서 교육, 수련, 경력 등 취득 요건을 확인해 주세요.'\n"
            "    : dateState === 'rolling'\n",
        ),
        (
            "  const eventSection = events.length\n",
            "  const scheduleHeading = dateState === 'no_common_exam'\n"
            "    ? '취득 절차' : `시험일정 <span class=\"section-count\">${countFormat.format(events.length)}건</span>`;\n"
            "  const scheduleCaveat = dateState === 'no_common_exam'\n"
            "    ? '' : '<p class=\"source-note\">시험 기간은 개별 시험장의 예약 가능 날짜와 다를 수 있습니다.</p>';\n"
            "  const eventSection = events.length\n",
        ),
        (
            '<section class="detail-section"><h3>시험일정 <span class="section-count">${countFormat.format(events.length)}건</span></h3>${lookup}${noNextNotice}${eventSection}${events.some((event) => String(event.source_record_id || \'\').startsWith(\'KFSI:fire-safety:\')) ? \'<p class="source-note">같은 날짜와 시험장이어도 공식 접수 ID가 다르면 별도 접수 회차입니다.</p>\' : \'\'}<p class="source-note">시험 기간은 개별 시험장의 예약 가능 날짜와 다를 수 있습니다.</p></section>',
            '<section class="detail-section"><h3>${scheduleHeading}</h3>${lookup}${noNextNotice}${eventSection}${events.some((event) => String(event.source_record_id || \'\').startsWith(\'KFSI:fire-safety:\')) ? \'<p class="source-note">같은 날짜와 시험장이어도 공식 접수 ID가 다르면 별도 접수 회차입니다.</p>\' : \'\'}${scheduleCaveat}</section>',
        ),
    )
    for old, new in edits:
        content = replace_once(content, old, new, file)
    return content


def change_notes(content: str, ids: tuple[str, ...], file: str) -> tuple[str, tuple[str, ...]]:
    obj = json.loads(content)
    present = tuple(identifier for identifier in ids if identifier in obj.get("by_qualification", {}))
    for identifier in present:
        pattern = re.compile(r'("' + re.escape(identifier) + r'": \{)(.*?)(\n    \})', re.S)
        match = pattern.search(content)
        if not match:
            raise AssertionError(f"{file}: missing note block for {identifier}")
        block = match.group(0)
        old_kind = obj["by_qualification"][identifier]["kind"]
        old_label = obj["by_qualification"][identifier]["status_label"]
        if not obj["by_qualification"][identifier].get("url") or not obj["by_qualification"][identifier].get("note"):
            raise AssertionError(f"{file}: official URL and explanation required for {identifier}")
        changed = block.replace(f'"kind": "{old_kind}"', '"kind": "no_common_exam"', 1)
        changed = changed.replace(f'"status_label": "{old_label}"',
                                  '"status_label": "공통 시험일 없음"', 1)
        if changed == block:
            raise AssertionError(f"{file}: no change for {identifier}")
        content = content[:match.start()] + changed + content[match.end():]
    return content, present


def build_changes() -> dict[str, tuple[str, str]]:
    ids = audited_ids()
    original = {file: (ROOT / file).read_text(encoding="utf-8") for file in TARGET_FILES}
    modified = dict(original)
    modified["web/server.py"] = change_server(original["web/server.py"], ids)
    modified["web/public/app.js"] = change_app(original["web/public/app.js"])
    covered: list[str] = []
    for file in (FIRST_NOTES, SECOND_NOTES):
        modified[file], present = change_notes(original[file], ids, file)
        covered.extend(present)
    if len(covered) != 8 or set(covered) != set(ids):
        raise AssertionError(f"Audit IDs not covered exactly once: {covered!r}")
    for file in TARGET_FILES[2:]:
        parsed = json.loads(modified[file])
        for identifier in ids:
            if identifier in parsed.get("by_qualification", {}):
                note = parsed["by_qualification"][identifier]
                assert note["kind"] == "no_common_exam"
                assert note["status_label"] == "공통 시험일 없음"
    return {file: (original[file], modified[file]) for file in TARGET_FILES}


def make_patch(changes: dict[str, tuple[str, str]]) -> str:
    return "".join(
        "".join(difflib.unified_diff(
            before.splitlines(keepends=True), after.splitlines(keepends=True),
            fromfile=f"a/{file}", tofile=f"b/{file}", n=3,
        ))
        for file, (before, after) in changes.items()
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path,
                        default=ROOT / "proposal_no_common_exam_20261206_child.patch")
    args = parser.parse_args()
    changes = build_changes()
    args.out.write_text(make_patch(changes), encoding="utf-8", newline="\n")
    print(f"Wrote {args.out} with {len(audited_ids())} audited qualifications")
