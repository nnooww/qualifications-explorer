"""Check the independently proposed UI state before or after patch application."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
import tempfile
import types
import unittest
from contextlib import closing
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from propose_no_common_exam_20261206_child import (  # noqa: E402
    FIRST_NOTES, SECOND_NOTES, audited_ids, build_changes,
)


def proposed_files() -> dict[str, str]:
    server = (ROOT / "web/server.py").read_text(encoding="utf-8")
    if "NO_COMMON_EXAM_QUALIFICATIONS = frozenset({" in server:
        return {name: (ROOT / name).read_text(encoding="utf-8") for name in
                ("web/server.py", "web/public/app.js", FIRST_NOTES, SECOND_NOTES)}
    return {name: after for name, (_, after) in build_changes().items()}


def isolated_date_state(server_source: str):
    tree = ast.parse(server_source)
    names = {
        "CHECKED_NO_DATE_SOURCE_KINDS", "CONFIRMED_NO_DATE_QUALIFICATIONS",
        "NO_COMMON_EXAM_QUALIFICATIONS", "PERSONAL_EXAM_SOURCE_KINDS",
    }
    selected = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id in names for target in node.targets):
            selected.append(node)
        elif isinstance(node, ast.FunctionDef) and node.name == "schedule_date_state":
            selected.append(node)
    namespace: dict = {}
    exec(compile(ast.Module(body=selected, type_ignores=[]), "proposed_server", "exec"), namespace)
    assert names <= namespace.keys()
    return namespace["schedule_date_state"]


class NoCommonExamProposalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = proposed_files()
        cls.ids = audited_ids()
        cls.sources = {}
        for name in (FIRST_NOTES, SECOND_NOTES):
            cls.sources.update(json.loads(cls.files[name])["by_qualification"])

    def test_exactly_eight_audited_sources_have_new_kind_and_label(self):
        for identifier in self.ids:
            with self.subTest(identifier=identifier):
                note = self.sources[identifier]
                self.assertEqual(note["kind"], "no_common_exam")
                self.assertEqual(note["status_label"], "공통 시험일 없음")
                self.assertTrue(note["url"] and note["note"])

    def test_server_distinguishes_nonexam_from_unpublished_and_unverified(self):
        classify = isolated_date_state(self.files["web/server.py"])
        for identifier in self.ids:
            with self.subTest(identifier=identifier):
                source = self.sources[identifier]
                self.assertEqual(classify("unsupported", False, source,
                                          qualification_id=identifier), "no_common_exam")
                self.assertEqual(classify("unsupported", True, source,
                                          qualification_id=identifier), "dated")
                self.assertEqual(classify("unsupported", False,
                                          {**source, "url": ""},
                                          qualification_id=identifier), "unverified")
        self.assertEqual(classify("unsupported", False,
                                  self.sources[self.ids[0]],
                                  qualification_id="NP:unreviewed"), "unverified")
        self.assertEqual(classify("unsupported", False, {
            "kind": "official_notice", "url": "https://example.org/notice",
            "note": "다음 회차 공고 없음"}, qualification_id="NP:응급구조사"),
            "checked_no_date")

    def test_proposed_server_integration_uses_exact_source_notes(self):
        sys.path.insert(0, str(ROOT / "web"))
        module = types.ModuleType("proposed_server_no_common_exam")
        module.__file__ = str(ROOT / "web/server.py")
        exec(compile(self.files["web/server.py"], module.__file__, "exec"),
             module.__dict__)
        module.QUALIFICATION_SCHEDULE_SOURCES.update(
            {identifier: self.sources[identifier] for identifier in self.ids}
        )
        with closing(module.connect()) as connection:
            for identifier in self.ids:
                with self.subTest(identifier=identifier):
                    row = connection.execute(
                        "SELECT name, managing_body FROM qualification WHERE id=?",
                        (identifier,),
                    ).fetchone()
                    self.assertIsNotNone(row)
                    item = {"id": identifier, "name": row["name"],
                            "family": "national_professional",
                            "managing_body": row["managing_body"], "has_schedule": False}
                    module.apply_schedule_lookup(connection, item, None, None)
                    lookup = item["schedule_lookup"]
                    self.assertIsNone(item["next_exam_start"])
                    self.assertEqual(lookup["date_state"], "no_common_exam")
                    self.assertEqual(lookup["source_kind"], "no_common_exam")
                    self.assertEqual(lookup["status_label"], "공통 시험일 없음")
                    self.assertEqual(lookup["source_url"], self.sources[identifier]["url"])

    def test_card_and_detail_show_procedure_without_zero_exam_heading(self):
        script = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const app = fs.readFileSync(process.argv[1], 'utf8');
const context = { document: { querySelector: () => ({ value: '' }) }, URL, Intl, Date };
vm.createContext(context);
vm.runInContext(app.split('const delayedSearch =')[0]
  + '\nthis.ui = { resultMarkup, detailMarkup, scheduleLookupMarkup };', context);
const lookup = {
  status: 'unsupported', date_state: 'no_common_exam',
  source_kind: 'no_common_exam', status_label: '공통 시험일 없음',
  reason: '공식 안내는 지정 수련을 거친 뒤 자격을 신청하는 절차를 설명합니다.',
  source_url: 'https://example.org/official', source_label: '공식 출처',
};
const item = {
  id: 'NP:정신건강사회복지사', name: '정신건강사회복지사',
  family: 'national_professional', schedule_lookup: lookup,
};
const card = context.ui.resultMarkup(item);
const detail = context.ui.detailMarkup({ qualification: item, exam_events: [] });
assert.match(card, /취득 절차/);
assert.match(card, /공통 시험일 없음/);
assert.match(detail, /<h3>취득 절차<\/h3>/);
assert.match(detail, /공통 시험일 없음/);
assert.match(detail, /공식 안내는 지정 수련/);
assert.doesNotMatch(card + detail, /아직 확인 못함|시험일정 <span class="section-count">0건/);
assert.doesNotMatch(detail, /시험 기간은 개별 시험장의 예약 가능 날짜/);
const unchecked = { ...item, schedule_lookup: {
  ...lookup, date_state: 'unverified', source_kind: 'issuer_exam_guide',
  status_label: '',
} };
assert.match(context.ui.resultMarkup(unchecked), /아직 확인 못함/);
assert.doesNotMatch(context.ui.resultMarkup(unchecked), /공통 시험일 없음/);
console.log('PASS: nonexam card, detail, and unverified control');
"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "app.js"
            path.write_text(self.files["web/public/app.js"], encoding="utf-8")
            result = subprocess.run(["node", "-e", script, str(path)],
                                    text=True, capture_output=True, check=False)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
