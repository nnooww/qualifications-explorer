"""Check the standalone second batch of no-common-exam evidence and patch."""

from __future__ import annotations

import ast
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from prepare_no_common_exam_next_20261206_child import (  # noqa: E402
    AUDIT, CANDIDATES, FIRST, PATCH, SECOND,
)


def preview_files() -> dict[str, str]:
    filenames = ("web/server.py", FIRST, SECOND)
    with tempfile.TemporaryDirectory() as directory:
        temp = Path(directory)
        for filename in filenames:
            (temp / filename).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / filename, temp / filename)
        sources = json.loads((temp / FIRST).read_text(encoding="utf-8"))["by_qualification"]
        sources.update(json.loads((temp / SECOND).read_text(encoding="utf-8"))["by_qualification"])
        if not all(sources[identifier]["kind"] == "no_common_exam" for identifier in CANDIDATES):
            result = subprocess.run(["git", "apply", str(PATCH)], cwd=temp,
                                    capture_output=True, text=True, encoding="utf-8")
            if result.returncode:
                raise AssertionError(result.stderr)
        return {filename: (temp / filename).read_text(encoding="utf-8") for filename in filenames}


def classifier(server_source: str):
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
    return namespace["schedule_date_state"]


class NoCommonExamNextProposalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.audit = json.loads(AUDIT.read_text(encoding="utf-8"))
        cls.files = preview_files()
        cls.sources = json.loads(cls.files[FIRST])["by_qualification"]
        cls.sources.update(json.loads(cls.files[SECOND])["by_qualification"])

    def test_evidence_identifies_exact_active_catalog_records_and_raw_hashes(self):
        self.assertEqual(self.audit["target_count"], 10)
        self.assertEqual({t["qualification_id"] for t in self.audit["targets"]}, set(CANDIDATES))
        for target in self.audit["targets"]:
            with self.subTest(identifier=target["qualification_id"]):
                self.assertEqual(target["catalog"]["family"], "national_professional")
                self.assertEqual(target["catalog"]["exam_event_count"], 0)
                self.assertEqual(target["catalog"]["qnet_catalog_map_count"], 0)
                self.assertEqual(target["source"]["http_status"], 200)
                raw = (ROOT / target["source"]["raw_file"]).read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), target["source"]["sha256"])

    def test_proposed_notes_and_whitelist_classify_without_inventing_dates(self):
        classify = classifier(self.files["web/server.py"])
        for identifier in CANDIDATES:
            with self.subTest(identifier=identifier):
                source = self.sources[identifier]
                self.assertEqual(source["kind"], "no_common_exam")
                self.assertEqual(source["status_label"], "공통 시험일 없음")
                self.assertEqual(source["url"], CANDIDATES[identifier]["url"])
                self.assertEqual(classify("unsupported", False, source,
                                          qualification_id=identifier), "no_common_exam")
                self.assertEqual(classify("unsupported", False, {**source, "url": ""},
                                          qualification_id=identifier), "unverified")
                self.assertEqual(classify("unsupported", True, source,
                                          qualification_id=identifier), "dated")

    def test_real_exam_candidates_remain_outside_no_common_exam_state(self):
        classify = classifier(self.files["web/server.py"])
        self.assertEqual(classify("unsupported", False, {
            "kind": "official_notice", "url": "https://example.org/notice",
            "note": "시험 공고는 아직 없음",
        }, qualification_id="NP:축산물품질평가사"), "unverified")
        self.assertNotIn("NP:축산물품질평가사",
                         self.files["web/server.py"].split("NO_COMMON_EXAM_QUALIFICATIONS = frozenset({", 1)[1].split("})", 1)[0])


if __name__ == "__main__":
    unittest.main()
