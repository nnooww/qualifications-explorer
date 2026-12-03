"""Check the pinned K-DATA images and import in an isolated SQLite database."""

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from build_catalog import INSERT_QUALIFICATION, base_row, create_schema as create_catalog_schema
from build_exam_events import INSERT_EVENT, create_schema as create_event_schema, empty_event
from import_dataq_2027_notice import (
    BIGDATA_RESULTS, PAGES, QUALIFICATIONS, SOURCE_ID, SOURCE_URL, build_events,
    import_events, verify_images,
)


class Dataq2027NoticeTest(unittest.TestCase):
    def test_original_images_and_transcribed_dates(self):
        self.assertEqual(len(verify_images()), 64)
        self.assertEqual(len(PAGES), 3)
        events = build_events()
        self.assertEqual(len(events), 18)
        self.assertEqual(len({event["id"] for event in events}), 18)
        by_id = {event["id"]: event for event in events}
        self.assertEqual(by_id[f"{SOURCE_ID}:SQLD:67:written"]["exam_start"], "2027-11-14")
        self.assertEqual(by_id[f"{SOURCE_ID}:SQLD:67:written"]["registration_end"], "2027-10-18")
        self.assertEqual(by_id[f"{SOURCE_ID}:ADsP:55:written"]["registration_end"], "2027-10-01")
        self.assertEqual(by_id[f"{SOURCE_ID}:ADP:38:practical"]["result_date"], "2027-05-21")
        self.assertEqual(by_id[f"{SOURCE_ID}:DAP:68:written"]["result_date"], "2027-10-22")
        self.assertEqual(BIGDATA_RESULTS[14][2], "2027-07-16")
        self.assertEqual(BIGDATA_RESULTS[15][2], "2027-12-17")

    def test_repeatable_import_and_conflicting_bigdata_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            with closing(sqlite3.connect(Path(directory) / "test.sqlite3")) as connection:
                connection.row_factory = sqlite3.Row
                create_catalog_schema(connection)
                create_event_schema(connection)
                for identifier in ("test-catalog", "moel-2027-non-qnet-plan"):
                    connection.execute(
                        "INSERT INTO source_dataset VALUES (?,?,?,?,?,?,?,?,?)",
                        (identifier, "test", "test", "https://example.org", "test", "2026-12-03",
                         None, "test", 4),
                    )
                source = {"id": "test-catalog"}
                for identifier, name in {(value[0], value[1]) for value in QUALIFICATIONS.values()}:
                    row = base_row(identifier, "private", name, source, 1)
                    row.update(managing_body="재단법인 한국데이터산업진흥원", status="등록완료")
                    connection.execute(INSERT_QUALIFICATION, row)
                row = base_row("LAW2026:368", "national_technical", "빅데이터분석기사", source, 2)
                row.update(grade="기사")
                connection.execute(INSERT_QUALIFICATION, row)
                for round_no, (identifier, exam_day, _) in BIGDATA_RESULTS.items():
                    event = empty_event(identifier, "moel-2027-non-qnet-plan", round_no,
                                        "빅데이터분석기사", {"printed_result_year": "26"})
                    event.update(
                        qualification_id="LAW2026:368", phase="practical",
                        round_label=f"제{round_no}회", exam_start=exam_day, exam_end=exam_day,
                        source_record_url="https://www.moel.go.kr/original.pdf",
                    )
                    connection.execute(INSERT_EVENT, event)

                events = build_events()
                digest = verify_images()
                import_events(connection, events, digest)
                first = connection.execute(
                    "SELECT raw_payload_json FROM exam_event WHERE id=?",
                    (BIGDATA_RESULTS[14][0],),
                ).fetchone()[0]
                import_events(connection, events, digest)
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)
                ).fetchone()[0], 18)
                updated = connection.execute(
                    "SELECT result_date,source_record_url,raw_payload_json FROM exam_event WHERE id=?",
                    (BIGDATA_RESULTS[14][0],),
                ).fetchone()
                self.assertEqual(updated["result_date"], "2027-07-16")
                self.assertEqual(updated["source_record_url"], SOURCE_URL)
                self.assertEqual(updated["raw_payload_json"], first)
                self.assertEqual(
                    json.loads(updated["raw_payload_json"])["moel_original_source_record_url"],
                    "https://www.moel.go.kr/original.pdf",
                )

                connection.execute(
                    "UPDATE exam_event SET result_date='2026-07-16' WHERE id=?",
                    (BIGDATA_RESULTS[14][0],),
                )
                with self.assertRaisesRegex(ValueError, "MOEL big-data event changed"):
                    import_events(connection, events, digest)

    def test_dataq_source_note_is_current(self):
        path = Path(__file__).resolve().parents[1] / "private_high_annual_schedule_sources_20261128.json"
        sources = json.loads(path.read_text(encoding="utf-8"))["by_qualification"]
        for identifier in ("P:2008-0307", "P:2011-0771", "P:2014-1112"):
            self.assertEqual(sources[identifier]["url"], SOURCE_URL)
            self.assertNotIn("미발표", sources[identifier]["status_label"])
            self.assertNotIn("확인하지 못", sources[identifier]["note"])


if __name__ == "__main__":
    unittest.main()
