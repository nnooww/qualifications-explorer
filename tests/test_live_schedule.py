"""Checks for code-specific live schedule parsing and safe stored fallback."""

import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from threading import Lock
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))

import live_schedule
import server


class FakeResponse:
    def __init__(self, records, total_count=None):
        self.records = records
        self.total_count = len(records) if total_count is None else total_count

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self):
        return json.dumps(self.json()).encode("utf-8")

    def json(self):
        return {"response": {"header": {"resultCode": "00"}, "body": {
            "totalCount": self.total_count, "items": {"item": self.records}
        }}}


class FakeFlatResponse(FakeResponse):
    def __init__(self, records, total_count=None, result_code="00"):
        super().__init__(records, total_count)
        self.result_code = result_code

    def json(self):
        return {"header": {"resultCode": self.result_code}, "body": {
            "totalCount": self.total_count, "items": self.records,
        }}


class FakeInvalidJsonResponse(FakeResponse):
    def read(self):
        return b"{"


class LiveScheduleTests(unittest.TestCase):
    def test_next_saved_event_keeps_grade_scope_for_search_card(self):
        with closing(sqlite3.connect(":memory:")) as connection:
            connection.row_factory = sqlite3.Row
            connection.executescript("""
                CREATE TABLE source_dataset (id TEXT PRIMARY KEY, source_url TEXT);
                CREATE TABLE exam_event (
                    qualification_id TEXT, exam_start TEXT, exam_end TEXT,
                    phase TEXT, exam_title TEXT, round_label TEXT, schedule_year TEXT,
                    result_date TEXT, source_id TEXT
                );
                INSERT INTO source_dataset VALUES ('official', 'https://example.org');
                INSERT INTO exam_event VALUES
                    ('hanja', '2026-12-19', '2026-12-19', 'unspecified',
                     '제21회 한자능력급수 수시시험 (4급~8급)', '제21회 수시', '2026',
                     '2027-01-15', 'official');
            """)
            with patch.object(server, "date_today", return_value="2026-11-25"):
                event = server.next_saved_event(connection, "hanja")
        self.assertEqual(event["exam_title"], "제21회 한자능력급수 수시시험 (4급~8급)")
        with closing(sqlite3.connect(":memory:")) as connection:
            connection.row_factory = sqlite3.Row
            connection.executescript("""
                CREATE TABLE source_dataset (id TEXT PRIMARY KEY, source_url TEXT);
                CREATE TABLE exam_event (
                    qualification_id TEXT, exam_start TEXT, exam_end TEXT,
                    phase TEXT, exam_title TEXT, round_label TEXT,
                    schedule_year TEXT, result_date TEXT, source_id TEXT
                );
                INSERT INTO source_dataset VALUES ('official', 'https://example.org');
                INSERT INTO exam_event VALUES
                    ('cafe', '2026-11-26', '2026-11-26', 'practical',
                     '카페바리스타2급 실기', '2급', '2026', NULL, 'official'),
                    ('cafe', '2026-12-08', '2026-12-08', 'written',
                     '카페바리스타1급 필기', '1급', '2026', NULL, 'official');
            """)
            with patch.object(server, "date_today", return_value="2026-11-25"):
                first_grade = server.next_saved_event(connection, "cafe", requested_grade=1)
                second_grade = server.next_saved_event(connection, "cafe", requested_grade=2)
        self.assertEqual(first_grade["exam_start"], "2026-12-08")
        self.assertEqual(second_grade["exam_start"], "2026-11-26")
        self.assertEqual(server.event_grades({"exam_title": "4급~8급", "round_label": ""}),
                         {4, 5, 6, 7, 8})

    def test_unoperated_national_is_hidden_but_unknown_status_remains_visible(self):
        with closing(sqlite3.connect(":memory:")) as connection:
            connection.row_factory = sqlite3.Row
            connection.executescript("""
                CREATE TABLE qualification (
                    id TEXT PRIMARY KEY, name TEXT, family TEXT, grade TEXT,
                    managing_body TEXT, ministry TEXT, status TEXT, registered_on TEXT,
                    registration_number TEXT, source_id TEXT
                );
                CREATE TABLE source_dataset (
                    id TEXT PRIMARY KEY, source_url TEXT, retrieved_at_kst TEXT
                );
                CREATE TABLE qnet_catalog_map (
                    qualification_id TEXT, qnet_code TEXT, raw_payload_json TEXT
                );
                CREATE TABLE exam_event (
                    qualification_id TEXT, exam_start TEXT, exam_end TEXT,
                    phase TEXT, exam_title TEXT, round_label TEXT,
                    schedule_year TEXT, result_date TEXT,
                    source_id TEXT, qualification_code TEXT
                );
                INSERT INTO source_dataset VALUES ('test', 'https://example.org', NULL);
                INSERT INTO qualification (id,name,family,status,source_id)
                    VALUES ('unoperated','부조종사','national_professional','미운영','test');
                INSERT INTO qualification (id,name,family,status,source_id)
                    VALUES ('unknown','상태미확인자격','national_professional',NULL,'test');
                INSERT INTO exam_event (qualification_id,exam_start,exam_end,phase,schedule_year,source_id)
                    VALUES ('unknown','2020-01-01','2020-01-01','written','2020','test');
            """)
            hidden = server.qualifications(connection, {"q": ["부조종사"]})
            visible = server.qualifications(connection, {"q": ["상태미확인자격"]})
            listed = server.qualifications(connection, {"family": ["national_professional"]})
            counts = server.stats(connection)
        self.assertEqual(hidden["total"], 0)
        self.assertEqual(visible["total"], 1)
        self.assertEqual(visible["items"][0]["schedule_lookup"]["status"], "unsupported")
        self.assertEqual(listed["total"], 1)
        self.assertEqual(counts["total_qualifications"], 1)

    def test_parses_only_requested_code_and_dates(self):
        record = {
            "implYy": "2027", "qualgbCd": "T", "jmCd": "1234",
            "description": "2027년 제1회", "implSeq": "1",
            "docRegStartDt": "20270101", "docRegEndDt": "20270103",
            "docExamStartDt": "20270120", "docExamEndDt": "20270122",
            "docPassDt": "20270205", "pracExamStartDt": "20270310",
        }
        events = live_schedule.normalized_events(record, 2027, "1234", "T", 1)
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0]["exam_start"], "2027-01-20")
        self.assertEqual(events[0]["exam_end"], "2027-01-22")
        self.assertEqual(events[1]["exam_start"], "2027-03-10")
        corrupt = live_schedule.normalized_events(
            {**record, "description": "2027년 \ufffd회"}, 2027, "1234", "T", 1
        )
        self.assertIsNone(corrupt[0]["exam_title"])
        with self.assertRaises(live_schedule.ScheduleError):
            live_schedule.normalized_events({**record, "jmCd": "9999"}, 2027, "1234", "T", 1)
        with self.assertRaises(live_schedule.ScheduleError):
            live_schedule.normalized_events({**record, "docExamStartDt": "20270199"}, 2027, "1234", "T", 1)

    def test_each_lookup_fetches_a_new_official_response(self):
        client = live_schedule.LiveScheduleClient(key="test-key")
        first_record = {"implYy": "2027", "qualgbCd": "S", "docExamStartDt": "20270201"}
        second_record = {"implYy": "2027", "qualgbCd": "S", "docExamStartDt": "20270202"}
        with patch.object(live_schedule, "urlopen", side_effect=[
            FakeResponse([]), FakeResponse([first_record]),
            FakeResponse([]), FakeResponse([second_record]),
        ]) as get:
            first = client.lookup("1234", "S", (2026, 2027))
            second = client.lookup("1234", "S", (2026, 2027))
        self.assertEqual(first.status, "live")
        self.assertEqual(first.events[0]["phase_raw"], "1차")
        self.assertEqual(first.events[0]["exam_start"], "2027-02-01")
        self.assertEqual(second.events[0]["exam_start"], "2027-02-02")
        self.assertEqual(get.call_count, 4)
        query = parse_qs(urlsplit(get.call_args_list[1].args[0]).query)
        self.assertEqual(query["jmCd"], ["1234"])
        self.assertEqual(query["numOfRows"], ["50"])

    def test_accepts_flat_gateway_json_and_empty_next_year(self):
        client = live_schedule.LiveScheduleClient(key="test-key")
        record = {
            "implYy": "2026", "qualgbCd": "T", "jmCd": "6921",
            "docExamStartDt": "20261201", "docExamEndDt": "20261203",
        }
        with patch.object(live_schedule, "urlopen", side_effect=[
            FakeFlatResponse([record]), FakeFlatResponse([]),
        ]):
            result = client.lookup("6921", "T", (2026, 2027))
        self.assertEqual(result.status, "live")
        self.assertIsNotNone(result.checked_at_kst)
        self.assertEqual(len(result.events), 1)
        self.assertEqual(result.events[0]["exam_start"], "2026-12-01")
        self.assertEqual(result.events[0]["exam_end"], "2026-12-03")

    def test_fetches_every_page_and_rejects_a_changing_total(self):
        client = live_schedule.LiveScheduleClient(key="test-key")
        first_page = [{"row": index} for index in range(50)]
        final_page = [{"row": 50}]
        with patch.object(live_schedule, "urlopen", side_effect=[
            FakeFlatResponse(first_page, total_count=51),
            FakeFlatResponse(final_page, total_count=51),
        ]) as opener:
            records = client._fetch_year("6921", "T", 2026)
        self.assertEqual(len(records), 51)
        self.assertEqual([parse_qs(urlsplit(call.args[0]).query)["pageNo"][0]
                          for call in opener.call_args_list], ["1", "2"])
        with patch.object(live_schedule, "urlopen", side_effect=[
            FakeFlatResponse(first_page, total_count=51),
            FakeFlatResponse(final_page, total_count=52),
        ]):
            with self.assertRaises(live_schedule.ScheduleError):
                client._fetch_year("6921", "T", 2026)

    def test_first_connection_failure_retries_the_same_page(self):
        client = live_schedule.LiveScheduleClient(key="test-key")
        record = {
            "implYy": "2026", "qualgbCd": "T", "jmCd": "6921",
            "docExamStartDt": "20261201",
        }
        with patch.object(live_schedule, "urlopen", side_effect=[
            URLError("temporary connection failure"),
            FakeFlatResponse([record]), FakeFlatResponse([]),
        ]) as opener:
            result = client.lookup("6921", "T", (2026, 2027))
        self.assertEqual(result.status, "live")
        self.assertEqual(result.events[0]["exam_start"], "2026-12-01")
        self.assertEqual(opener.call_count, 3)
        self.assertEqual(opener.call_args_list[0].args[0], opener.call_args_list[1].args[0])
        self.assertEqual(opener.call_args_list[0].kwargs["timeout"], 5)

    def test_network_failure_after_retries_never_exposes_key(self):
        client = live_schedule.LiveScheduleClient(key="secret-key")
        with patch.object(live_schedule, "urlopen", side_effect=URLError(
            "https://example/?serviceKey=secret-key"
        )) as opener:
            result = client.lookup("1234", "T", (2026, 2027))
        self.assertEqual(result.status, "unavailable")
        self.assertEqual(opener.call_count, 3)
        self.assertNotIn("secret-key", result.reason)

    def test_multi_search_caches_code_and_skips_empty_kind_year(self):
        client = live_schedule.LiveScheduleClient(key="test-key")
        record = {
            "implYy": "2026", "qualgbCd": "T", "jmCd": "6921",
            "docExamStartDt": "20261201", "docExamEndDt": "20261203",
        }

        def page(url):
            query = parse_qs(urlsplit(url).query)
            year = query["implYy"][0]
            if "jmCd" not in query:
                return FakeResponse([] if year == "2027" else [{}]).json()
            self.assertEqual(year, "2026")
            self.assertEqual(query["jmCd"], ["6921"])
            return FakeResponse([record]).json()

        with patch.object(client, "_load_page", side_effect=page) as load:
            first = client.lookup_search("6921", "T", (2026, 2027))
            second = client.lookup_search("6921", "T", (2026, 2027))
        self.assertEqual(first.status, "live")
        self.assertEqual(first.events[0]["exam_start"], "2026-12-01")
        self.assertEqual(first, second)
        self.assertEqual(load.call_count, 3)

    def test_untrusted_kind_probe_still_checks_each_code(self):
        client = live_schedule.LiveScheduleClient(key="test-key")
        calls = []

        def page(url):
            query = parse_qs(urlsplit(url).query)
            calls.append(query)
            if "jmCd" not in query:
                return FakeFlatResponse([], result_code="930").json()
            return FakeResponse([]).json()

        with patch.object(client, "_load_page", side_effect=page):
            result = client.lookup_search("6921", "T", (2026, 2027))
        self.assertEqual(result.status, "live")
        self.assertEqual(len(calls), 4)
        self.assertEqual(sum("jmCd" in query for query in calls), 2)

    def test_daily_budget_persists_and_returns_clear_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            budget_file = Path(directory) / "budget.sqlite3"
            client = live_schedule.LiveScheduleClient(
                key="test-key", budget_file=budget_file, daily_budget=2
            )
            with patch.object(live_schedule, "urlopen", side_effect=[
                FakeResponse([]), FakeResponse([]),
            ]) as opener:
                first = client.lookup("1234", "T", (2026, 2027))
                second = client.lookup("1234", "T", (2026, 2027))
            self.assertEqual(first.status, "live")
            self.assertEqual(second.status, "unavailable")
            self.assertIn("조회 한도", second.reason)
            self.assertEqual(opener.call_count, 2)

            restarted = live_schedule.LiveScheduleClient(
                key="test-key", budget_file=budget_file, daily_budget=2
            )
            with patch.object(live_schedule, "urlopen") as opener:
                after_restart = restarted.lookup("1234", "T", (2026,))
            self.assertEqual(after_restart.status, "unavailable")
            self.assertFalse(opener.called)

    def test_official_rate_limit_stops_followup_requests(self):
        client = live_schedule.LiveScheduleClient(key="test-key")
        with patch.object(live_schedule, "urlopen", return_value=FakeFlatResponse([], result_code="22")) as opener:
            first = client.lookup("1234", "T", (2026,))
            second = client.lookup("1234", "T", (2026,))
        self.assertEqual(first.status, "unavailable")
        self.assertEqual(second.status, "unavailable")
        self.assertIn("호출 제한", second.reason)
        self.assertEqual(opener.call_count, 1)

    def test_http_json_result_and_data_errors_are_not_retried(self):
        client = live_schedule.LiveScheduleClient(key="test-key")
        invalid_date = {
            "implYy": "2026", "qualgbCd": "T", "jmCd": "6921",
            "docExamStartDt": "20260199",
        }
        failures = (
            HTTPError("https://example/", 503, "Unavailable", None, None),
            FakeInvalidJsonResponse([]),
            FakeFlatResponse([], result_code="930"),
            FakeFlatResponse([invalid_date]),
        )
        for failure in failures:
            with self.subTest(failure=type(failure).__name__):
                with patch.object(live_schedule, "urlopen", side_effect=[failure]) as opener:
                    result = client.lookup("6921", "T", (2026,))
                self.assertEqual(result.status, "unavailable")
                self.assertEqual(opener.call_count, 1)

    def test_unmatched_live_sitting_keeps_other_official_plan_dates(self):
        with closing(server.connect()) as connection:
            row = connection.execute(
                "SELECT q.id FROM qualification q JOIN qnet_catalog_map m ON m.qualification_id=q.id "
                "JOIN exam_event e ON e.qualification_id=q.id "
                "WHERE e.schedule_year='2027' AND NOT EXISTS ("
                "SELECT 1 FROM exam_event old WHERE old.qualification_id=q.id "
                "AND old.schedule_year='2026' AND COALESCE(old.exam_end,old.exam_start)>=?"
                ") LIMIT 1", (server.date_today(),)
            ).fetchone()
            self.assertIsNotNone(row)
            identifier = row["id"]
            qnet = connection.execute(
                "SELECT qnet_code FROM qnet_catalog_map WHERE qualification_id=? LIMIT 1", (identifier,)
            ).fetchone()[0]
            fake_event = {
                "id": "qnet-integrated-live:2027:T:test:1:written",
                "source_id": "qnet-integrated-live",
                "source_url": live_schedule.SOURCE_URL,
                "qualification_code": qnet,
                "qualification_type": "T",
                "exam_title": "검증된 응답",
                "round_label": "1",
                "phase": "written",
                "phase_raw": "필기",
                "schedule_year": "2027",
                "exam_start": "2027-01-15",
                "exam_end": "2027-01-15",
                "registration_start": "2027-01-01",
                "registration_end": "2027-01-02",
                "result_date": "2027-02-01",
                "result_date_end": None,
                "quality_issue": None,
                "needs_review": False,
            }
            result = live_schedule.LookupResult(
                "live", (fake_event,), "2026-11-24T12:00:00+09:00", None, (2026, 2027)
            )
            with patch.object(server.LIVE_SCHEDULES, "lookup", return_value=result):
                detail = server.qualification_detail(connection, identifier)
        self.assertEqual(detail["qualification"]["schedule_lookup"]["status"], "live")
        future_2027 = [event for event in detail["exam_events"]
                       if event.get("schedule_year") == "2027"
                       and (event.get("exam_end") or event.get("exam_start") or "") >= server.date_today()]
        self.assertEqual(sum(event["source_id"] == "qnet-integrated-live"
                             for event in future_2027), 1)
        saved = [event for event in future_2027
                 if event["source_id"] != "qnet-integrated-live"]
        self.assertTrue(saved)
        self.assertTrue(all("공식 공고 일정" in event.get("schedule_note", "")
                            for event in saved))

    def test_exact_search_refreshes_one_code_when_configured(self):
        fake_event = {
            "schedule_year": "2026", "exam_start": "2026-11-25",
            "exam_end": "2026-11-25", "phase": "written",
        }
        result = live_schedule.LookupResult(
            "live", (fake_event,), "2026-11-24T12:00:00+09:00", None, (2026, 2027)
        )
        with closing(server.connect()) as connection, \
                patch.object(server.LIVE_SCHEDULES, "key", "test-key"), \
                patch.object(server.LIVE_SCHEDULES, "lookup", return_value=result) as lookup, \
                patch.object(server, "date_today", return_value="2026-11-24"):
            page = server.qualifications(connection, {"q": ["프로그래밍기능사"]})
        self.assertEqual(page["total"], 1)
        self.assertEqual(lookup.call_count, 1)
        self.assertEqual(page["items"][0]["schedule_lookup"]["status"], "live")
        self.assertEqual(page["items"][0]["next_exam_start"], "2026-11-25")

    def test_multi_result_search_refreshes_all_visible_qnet_codes(self):
        fake_event = {
            "schedule_year": "2026", "exam_start": "2026-12-15",
            "exam_end": "2026-12-15", "phase": "written",
        }
        result = live_schedule.LookupResult(
            "live", (fake_event,), "2026-11-24T12:00:00+09:00", None, (2026, 2027)
        )
        with closing(server.connect()) as connection, \
                patch.object(server.LIVE_SCHEDULES, "key", "test-key"), \
                patch.object(server.LIVE_SCHEDULES, "lookup") as fresh_lookup, \
                patch.object(server.LIVE_SCHEDULES, "lookup_search", return_value=result) as search_lookup, \
                patch.object(server, "date_today", return_value="2026-11-24"):
            page = server.qualifications(connection, {"q": ["정처기"]})
        self.assertEqual(page["total"], 3)
        self.assertFalse(fresh_lookup.called)
        self.assertEqual(search_lookup.call_count, 3)
        self.assertTrue(all(item["qnet_live_lookup_available"] for item in page["items"]))
        self.assertTrue(all(item["qnet_live_lookup_attempted"] for item in page["items"]))
        self.assertTrue(all(item["schedule_lookup"]["status"] == "live"
                            for item in page["items"]))
        self.assertTrue(all(item["next_exam_start"] == "2026-12-15"
                            for item in page["items"]))

    def test_all_591_mapped_qualifications_can_enrich_search_cards(self):
        result = live_schedule.LookupResult(
            "live", (), "2026-11-24T12:00:00+09:00", None, (2026, 2027)
        )
        seen: list[tuple[str, str]] = []
        seen_lock = Lock()

        def record_lookup(code: str, kind: str, years: tuple[int, ...]):
            with seen_lock:
                seen.append((code, kind))
            return result

        with closing(server.connect()) as connection:
            rows = connection.execute(
                "SELECT q.id, q.name, q.family, q.grade, q.managing_body, q.ministry, "
                "q.status, q.registered_on, s.source_url, "
                "EXISTS(SELECT 1 FROM exam_event e WHERE e.qualification_id=q.id) AS has_schedule "
                "FROM qualification q JOIN qnet_catalog_map m ON m.qualification_id=q.id "
                "JOIN source_dataset s ON s.id=q.source_id ORDER BY q.id"
            ).fetchall()
            items = [dict(row) for row in rows]
            unique_identities = connection.execute(
                "SELECT COUNT(*) FROM (SELECT DISTINCT m.qnet_code, q.family "
                "FROM qualification q JOIN qnet_catalog_map m ON m.qualification_id=q.id)"
            ).fetchone()[0]
            with patch.object(server.LIVE_SCHEDULES, "key", "test-key"), \
                    patch.object(server.LIVE_SCHEDULES, "lookup_search", side_effect=record_lookup):
                enriched = server.enrich_qualification_items(connection, items, fetch_live_search=True)
        self.assertEqual(len(enriched), 591)
        self.assertEqual(len(seen), unique_identities)
        self.assertEqual(len(set(seen)), unique_identities)
        self.assertTrue(all(item["qnet_live_lookup_attempted"] for item in enriched))
        self.assertTrue(all("schedule_lookup" in item for item in enriched))

    def test_zero_row_api_year_keeps_separate_official_2027_plan(self):
        identifier = "NT:기사:정보처리기사"
        checked_at = "2026-11-24T12:00:00+09:00"
        with closing(server.connect()) as connection:
            expected = connection.execute(
                "SELECT exam_start, source_id FROM exam_event "
                "WHERE qualification_id=? AND schedule_year='2027' "
                "AND exam_start>'2026-11-24' ORDER BY exam_start LIMIT 1",
                (identifier,),
            ).fetchone()
            self.assertIsNotNone(expected)
            self.assertTrue(expected["source_id"].startswith("moel-2027-"))
            result = live_schedule.LookupResult(
                "live", (), checked_at, None, (2026, 2027)
            )
            with patch.object(server, "date_today", return_value="2026-11-24"), \
                    patch.object(server.LIVE_SCHEDULES, "lookup", return_value=result):
                detail = server.qualification_detail(connection, identifier)
        qualification = detail["qualification"]
        self.assertEqual(qualification["schedule_lookup"]["status"], "stored")
        self.assertEqual(qualification["schedule_lookup"]["checked_at_kst"], checked_at)
        self.assertIn("공식 공고 일정입니다.",
                      qualification["schedule_lookup"]["reason"])
        self.assertEqual(qualification["next_exam_start"], expected["exam_start"])
        future_2027 = [event for event in detail["exam_events"]
                       if event.get("schedule_year") == "2027"
                       and event.get("exam_start") == expected["exam_start"]]
        self.assertTrue(future_2027)
        self.assertTrue(all(event["source_id"].startswith("moel-2027-")
                            and event.get("schedule_note") == "공식 공고 일정"
                            for event in future_2027))

    def test_registration_only_api_does_not_hide_official_2027_exam_plan(self):
        identifier = "NT:기사:정보처리기사"
        partial_event = {
            "id": "qnet-integrated-live:2027:T:1320:1:written",
            "source_id": "qnet-integrated-live",
            "source_url": live_schedule.SOURCE_URL,
            "schedule_year": "2027",
            "phase": "written",
            "exam_start": None,
            "exam_end": None,
            "registration_start": "2027-01-01",
            "registration_end": "2027-01-03",
        }
        result = live_schedule.LookupResult(
            "live", (partial_event,), "2026-11-24T12:00:00+09:00", None, (2026, 2027)
        )
        with closing(server.connect()) as connection, \
                patch.object(server, "date_today", return_value="2026-11-24"), \
                patch.object(server.LIVE_SCHEDULES, "lookup", return_value=result):
            detail = server.qualification_detail(connection, identifier)
        self.assertEqual(detail["qualification"]["schedule_lookup"]["status"], "stored")
        self.assertTrue(detail["qualification"]["next_exam_start"].startswith("2027-"))
        self.assertTrue(any(event["source_id"].startswith("moel-2027-")
                            and event.get("schedule_note") == "공식 공고 일정"
                            for event in detail["exam_events"]))

    def test_registration_only_api_is_labeled_partial_without_saved_future(self):
        partial_event = {
            "schedule_year": "2027", "exam_start": None, "exam_end": None,
            "registration_start": "2027-01-01", "phase": "written",
        }
        result = live_schedule.LookupResult(
            "live", (partial_event,), "2026-11-24T12:00:00+09:00", None, (2026, 2027)
        )
        with closing(server.connect()) as connection, \
                patch.object(server, "date_today", return_value="2026-11-24"):
            item = {"id": "unmapped-test-code", "family": "national_technical",
                    "has_schedule": False, "managing_body": None}
            server.apply_schedule_lookup(connection, item, ("1234", "T"), result)
        self.assertEqual(item["schedule_lookup"]["status"], "partial")
        self.assertIsNone(item["next_exam_start"])

    def test_live_year_replaces_only_its_own_saved_dates(self):
        identifier = "NT:기사:정보처리기사"
        fake_event = {
            "id": "qnet-integrated-live:2026:T:test:1:written",
            "source_id": "qnet-integrated-live",
            "source_url": live_schedule.SOURCE_URL,
            "schedule_year": "2026",
            "phase": "written",
            "exam_start": "2026-12-15",
            "exam_end": "2026-12-15",
        }
        result = live_schedule.LookupResult(
            "live", (fake_event,), "2026-11-24T12:00:00+09:00", None, (2026, 2027)
        )
        with closing(server.connect()) as connection, \
                patch.object(server, "date_today", return_value="2026-11-24"), \
                patch.object(server.LIVE_SCHEDULES, "lookup", return_value=result):
            detail = server.qualification_detail(connection, identifier)
        events_2026 = [event for event in detail["exam_events"]
                       if event.get("schedule_year") == "2026"]
        events_2027 = [event for event in detail["exam_events"]
                       if event.get("schedule_year") == "2027"]
        self.assertEqual([event["source_id"] for event in events_2026],
                         ["qnet-integrated-live"])
        self.assertTrue(any(event["source_id"].startswith("moel-2027-")
                            for event in events_2027))

    def test_partial_live_professional_year_keeps_later_preannounced_stages(self):
        identifier = "NP:공인노무사"
        live_first = {
            "id": "qnet-integrated-live:2027:S:9500:1:written",
            "source_id": "qnet-integrated-live",
            "source_url": live_schedule.SOURCE_URL,
            "schedule_year": "2027", "phase": "written", "phase_raw": "1차",
            "round_label": "36", "exam_title": "공인노무사 1차",
            "exam_start": "2027-05-15", "exam_end": "2027-05-15",
        }
        result = live_schedule.LookupResult(
            "live", (live_first,), "2026-11-28T13:30:00+09:00", None, (2026, 2027)
        )
        with closing(server.connect()) as connection, \
                patch.object(server.LIVE_SCHEDULES, "lookup", return_value=result), \
                patch.object(server, "date_today", return_value="2026-11-28"):
            detail = server.qualification_detail(connection, identifier)
        future = [event for event in detail["exam_events"]
                  if event.get("schedule_year") == "2027"]
        self.assertEqual(sum(event["source_id"] == "qnet-integrated-live" for event in future), 1)
        saved_stages = {event["phase_raw"] for event in future
                        if event["source_id"] == "qnet-2027-professional-preannouncement"}
        self.assertEqual(saved_stages, {"2차", "3차"})
        self.assertTrue(all("공식 공고 일정" in event.get("schedule_note", "")
                            for event in future
                            if event["source_id"] == "qnet-2027-professional-preannouncement"))
        self.assertEqual(detail["qualification"]["next_exam_start"], "2027-05-15")
        with closing(server.connect()) as connection, \
                patch.object(server.LIVE_SCHEDULES, "lookup", return_value=result), \
                patch.object(server, "date_today", return_value="2027-06-01"):
            later = server.qualification_detail(connection, identifier)
        self.assertEqual(later["qualification"]["next_exam_start"], "2027-08-28")
        self.assertEqual(later["qualification"]["schedule_lookup"]["status"], "stored")

    def test_failed_api_marks_stored_date_unverified(self):
        result = live_schedule.LookupResult(
            "unavailable", (), None, "공식 API를 확인하지 못했습니다.", (2026, 2027)
        )
        with closing(server.connect()) as connection, \
                patch.object(server.LIVE_SCHEDULES, "key", "test-key"), \
                patch.object(server.LIVE_SCHEDULES, "lookup", return_value=result):
            page = server.qualifications(connection, {"q": ["프로그래밍기능사"]})
            detail = server.qualification_detail(connection, page["items"][0]["id"])
        self.assertEqual(page["items"][0]["schedule_lookup"]["status"], "stored")
        self.assertIn("공식 공고 일정을 표시합니다.", page["items"][0]["schedule_lookup"]["reason"])
        self.assertEqual(page["items"][0]["next_exam_start"],
                         detail["qualification"]["next_exam_start"])


if __name__ == "__main__":
    unittest.main()
