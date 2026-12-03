from __future__ import annotations

import traceback
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import requests

from collect_integrated_schedule import collect


class IntegratedScheduleSecretTests(unittest.TestCase):
    def test_accepts_both_official_json_envelopes(self):
        data = {"header": {"resultCode": "00"},
                "body": {"totalCount": 1, "items": [{"jmCd": "1234"}]}}
        for payload in (data, {"response": data}):
            with self.subTest(wrapped="response" in payload):
                response = SimpleNamespace(
                    raise_for_status=lambda: None, json=lambda: payload
                )
                with patch.object(requests.Session, "get", return_value=response):
                    records, pages = collect(2027, "private-test-key")
                self.assertEqual((records, pages), ([{"jmCd": "1234"}], 1))

    def test_request_failure_does_not_print_service_key(self):
        secret = "private-test-key"
        with patch.object(requests.Session, "get", side_effect=requests.ConnectTimeout(
            f"https://apis.data.go.kr/?serviceKey={secret}"
        )):
            try:
                collect(2027, secret)
            except RuntimeError as exc:
                rendered = "".join(traceback.format_exception(exc))
                self.assertNotIn(secret, rendered)
                self.assertIn("Official Q-Net API request failed", str(exc))
            else:
                self.fail("Expected a sanitized request error")


if __name__ == "__main__":
    unittest.main()
