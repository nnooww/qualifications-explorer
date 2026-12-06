"""Audit the next group of qualifications granted without a common exam.

Only standalone audit, raw source snapshots, and a reviewable patch are written.
The catalog, source notes, server, and deployment files remain untouched.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import re
import sqlite3
from pathlib import Path

import requests


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw" / "no_common_exam_next_20261206_child"
AUDIT = ROOT / "audit_no_common_exam_next_20261206_child.json"
PATCH = ROOT / "proposal_no_common_exam_next_20261206_child.patch"
FIRST = "non_qnet_schedule_sources_firsthalf_20261125.json"
SECOND = "national_secondhalf_display_notes_20261125.json"

# Evidence is deliberately specific to each named national qualification.
# Internal course tests, application windows, and prerequisite qualification
# exams are not converted into this qualification's national exam date.
CANDIDATES = {
    "NP:아이돌봄사": {
        "file": SECOND,
        "basis": "지정 양성교육, 결격사유 확인, 자격검정과 인·적성검사를 거친 뒤 발급한다. 전국 공통 자격시험 회차는 안내하지 않는다.",
        "url": "https://www.mogef.go.kr/nw/enw/nw_enw_s001d.do?bbtSn=713596&mid=mda700",
    },
    "NP:안마사": {
        "file": SECOND,
        "basis": "의료법 제82조는 지정 학교 교육 또는 2년 이상 수련 뒤 시도지사의 자격인정을 요구한다.",
        "url": "https://law.go.kr/lsLinkCommonInfo.do?chrClsCd=010202&lsJoLnkSeq=1025773703",
    },
    "NP:어린이집원장": {
        "file": SECOND,
        "basis": "한국영유아보육·교육진흥원은 신청 서류와 결격사유를 확인해 자격요건을 심사하고 발급한다.",
        "url": "https://chrd.childcare.go.kr/ctis/content/cnt_intro_06.jsp",
    },
    "NP:의료사회복지사": {
        "file": SECOND,
        "basis": "사회복지사업법 제11조는 사회복지사 1급 국가시험과 의료사회복지사 지정기관 수련을 별도 단계로 구분한다.",
        "url": "https://www.law.go.kr/lsLinkCommonInfo.do?chrClsCd=010202&lsJoLnkSeq=1029732611",
    },
    "NP:정신건강간호사": {
        "file": SECOND,
        "basis": "국립정신건강센터는 지정기관 수련 또는 해당 경력에 따라 정신건강전문요원 자격증을 신청하도록 안내한다.",
        "url": "https://www.ncmh.go.kr/ncmh/board/openDataPoplView.do?board_id=ncmh_OPEN_BOARD_DATA&menu_cd=07_02&no=166",
    },
    "NP:정신건강작업치료사": {
        "file": SECOND,
        "basis": "국립정신건강센터는 지정기관 수련 또는 해당 경력에 따라 정신건강전문요원 자격증을 신청하도록 안내한다.",
        "url": "https://www.ncmh.go.kr/ncmh/board/openDataPoplView.do?board_id=ncmh_OPEN_BOARD_DATA&menu_cd=07_02&no=166",
    },
    "NP:종자관리사": {
        "file": SECOND,
        "basis": "종자산업법 시행령 제12조는 별도 종자관리사 시험이 아닌 관련 국가기술자격과 종자업무 경력을 자격기준으로 규정한다.",
        "url": "https://www.law.go.kr/LSW/lsLinkCommonInfo.do?lsJoLnkSeq=1021657079",
    },
    "NP:철도운행안전관리자": {
        "file": SECOND,
        "basis": "철도안전법 시행령 제60조는 인정 교육훈련기관의 교육 수료와 자격부여 신청을 규정한다.",
        "url": "https://law.go.kr/lsLinkCommonInfo.do?chrClsCd=010202&lspttninfSeq=64665",
    },
    "NP:평생교육사": {
        "file": SECOND,
        "basis": "국가평생교육진흥원은 관련 과목과 실습을 이수한 기관을 통해 자격증을 신청하도록 안내한다. 자격증 신청일정은 시험일이 아니다.",
        "url": "https://lledu.nile.or.kr/issue/application/",
    },
    "NP:데이터거래사": {
        "file": FIRST,
        "basis": "데이터산업법 제23조는 해당 경력·자격 기준을 충족하고 교육받은 전문가의 등록을 규정한다.",
        "url": "https://www.law.go.kr/lsLinkCommonInfo.do?lsJoLnkSeq=1017658309",
        "note": "데이터산업법은 관련 경력과 자격 기준을 충족하고 교육을 받은 사람의 등록을 규정합니다. 교육 회차는 공통 자격시험일이 아닙니다.",
    },
}

HELD = {
    "NP:한국어교원": "일부 경로의 서류심사 회차와 선행 검정 경로를 한 상태로 묶을 수 없다.",
    "NP:박물관·미술관학예사": "준학예사 시험 경로가 있어 공통 시험일 없음으로 단정하지 않는다.",
    "NP:축산물품질평가사": "법정 자격시험이 있어 다음 시험일 미공개 상태를 유지한다.",
    "NP:직업능력개발훈련교사": "여러 자격 취득 경로와 과정별 평가를 더 확인할 때까지 보류한다.",
}


def active_notes() -> dict[str, tuple[str, dict]]:
    notes: dict[str, tuple[str, dict]] = {}
    for filename in (FIRST, SECOND):
        parsed = json.loads((ROOT / filename).read_text(encoding="utf-8"))
        for identifier, note in parsed["by_qualification"].items():
            if identifier in CANDIDATES:
                if identifier in notes:
                    raise AssertionError(f"Duplicate note for {identifier}")
                notes[identifier] = filename, note
    return notes


def fetch_sources() -> dict[str, dict]:
    RAW.mkdir(parents=True, exist_ok=True)
    sources: dict[str, dict] = {}
    for idx, url in enumerate(dict.fromkeys(spec["url"] for spec in CANDIDATES.values()), start=1):
        response = requests.get(url, timeout=25, headers={"User-Agent": "Mozilla/5.0 (qualification-source-audit)"})
        response.raise_for_status()
        if len(response.content) < 100:
            raise AssertionError(f"Unexpectedly short official response: {url}")
        filename = f"official_{idx:02d}.html"
        (RAW / filename).write_bytes(response.content)
        sources[url] = {
            "url": url,
            "final_url": response.url,
            "http_status": response.status_code,
            "raw_file": str((RAW / filename).relative_to(ROOT)).replace("\\", "/"),
            "sha256": hashlib.sha256(response.content).hexdigest(),
            "bytes": len(response.content),
        }
    return sources


def catalog_records() -> dict[str, dict]:
    con = sqlite3.connect(ROOT / "catalog.sqlite3")
    con.row_factory = sqlite3.Row
    records: dict[str, dict] = {}
    for identifier in CANDIDATES:
        row = con.execute("SELECT id, family, name, managing_body, status FROM qualification WHERE id = ?", (identifier,)).fetchone()
        if row is None or row["family"] != "national_professional":
            raise AssertionError(f"Missing national qualification: {identifier}")
        event_count = con.execute("SELECT COUNT(*) FROM exam_event WHERE qualification_id = ?", (identifier,)).fetchone()[0]
        qnet_count = con.execute("SELECT COUNT(*) FROM qnet_catalog_map WHERE qualification_id = ?", (identifier,)).fetchone()[0]
        if event_count or qnet_count:
            raise AssertionError(f"Existing events or Q-Net map for {identifier}: {event_count}, {qnet_count}")
        records[identifier] = {**dict(row), "exam_event_count": event_count, "qnet_catalog_map_count": qnet_count}
    return records


def replace_note_block(content: str, identifier: str, before: dict, spec: dict) -> str:
    pattern = re.compile(r'("' + re.escape(identifier) + r'": \{)(.*?)(\n    \})', re.S)
    match = pattern.search(content)
    if match is None:
        raise AssertionError(f"Missing block for {identifier}")
    block = match.group(0)
    if not before.get("url") or not before.get("note"):
        raise AssertionError(f"Missing source explanation for {identifier}")
    changed = block.replace(f'"kind": "{before["kind"]}"', '"kind": "no_common_exam"', 1)
    changed = changed.replace(f'"status_label": "{before["status_label"]}"', '"status_label": "공통 시험일 없음"', 1)
    if spec.get("url") != before["url"]:
        changed = changed.replace(json.dumps(before["url"], ensure_ascii=False), json.dumps(spec["url"], ensure_ascii=False), 1)
    if spec.get("note"):
        changed = changed.replace(json.dumps(before["note"], ensure_ascii=False), json.dumps(spec["note"], ensure_ascii=False), 1)
    if changed == block:
        raise AssertionError(f"No change for {identifier}")
    return content[:match.start()] + changed + content[match.end():]


def prepare_patch(notes: dict[str, tuple[str, dict]]) -> str:
    filenames = ("web/server.py", FIRST, SECOND)
    originals = {filename: (ROOT / filename).read_text(encoding="utf-8") for filename in filenames}
    modified = dict(originals)
    server = originals["web/server.py"]
    marker = re.compile(r'NO_COMMON_EXAM_QUALIFICATIONS = frozenset\(\{\n(?P<body>.*?)\n\}\)', re.S)
    match = marker.search(server)
    if match is None:
        raise AssertionError("Missing existing no-common-exam whitelist")
    existing = re.findall(r'"(NP:[^"]+)"', match.group("body"))
    if len(existing) != 8 or set(existing) & set(CANDIDATES):
        raise AssertionError("Unexpected whitelist before patch")
    all_ids = sorted(set(existing) | set(CANDIDATES))
    new_block = 'NO_COMMON_EXAM_QUALIFICATIONS = frozenset({\n' + ''.join(
        f'    "{identifier}",\n' for identifier in all_ids
    ) + '})'
    modified["web/server.py"] = server[:match.start()] + new_block + server[match.end():]
    for identifier, spec in CANDIDATES.items():
        filename, before = notes[identifier]
        if filename != spec["file"]:
            raise AssertionError(f"Unexpected source file for {identifier}: {filename}")
        modified[filename] = replace_note_block(modified[filename], identifier, before, spec)
    for filename in (FIRST, SECOND):
        parsed = json.loads(modified[filename])
        for identifier, spec in CANDIDATES.items():
            if spec["file"] == filename:
                assert parsed["by_qualification"][identifier]["kind"] == "no_common_exam"
                assert parsed["by_qualification"][identifier]["status_label"] == "공통 시험일 없음"
    return ''.join(''.join(difflib.unified_diff(
        originals[filename].splitlines(keepends=True), modified[filename].splitlines(keepends=True),
        fromfile=f"a/{filename}", tofile=f"b/{filename}", n=3,
    )) for filename in filenames)


def main() -> None:
    notes = active_notes()
    if set(notes) != set(CANDIDATES):
        raise AssertionError(f"Source note mismatch: {set(CANDIDATES) - set(notes)}")
    records = catalog_records()
    sources = fetch_sources()
    targets = []
    for identifier, spec in CANDIDATES.items():
        filename, before = notes[identifier]
        targets.append({
            "qualification_id": identifier,
            "catalog": records[identifier],
            "existing_note_file": filename,
            "existing_note": before,
            "official_basis": spec["basis"],
            "source": sources[spec["url"]],
            "proposed_date_state": "no_common_exam",
            "proposed_status_label": "공통 시험일 없음",
            "date_insertion": None,
        })
    AUDIT.write_text(json.dumps({
        "checked_at_kst": "2026-12-06",
        "scope": "국가전문 자격 중 전국 공통 시험일이 없는 교육·수련·자격심사형",
        "target_count": len(targets),
        "targets": targets,
        "held": HELD,
        "rule": "교육·수련기관의 과정 평가, 발급 신청일, 선행 자격의 시험일은 해당 자격의 공통 시험일로 저장하지 않는다.",
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    PATCH.write_text(prepare_patch(notes), encoding="utf-8", newline="\n")
    print(f"Audited {len(targets)} qualifications; wrote {AUDIT.name} and {PATCH.name}")


if __name__ == "__main__":
    main()
