"""Public entry point checks for API parity and private-file isolation."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
import wsgi


def request(path: str, method: str = "GET", query: str = ""):
    captured = {}

    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = dict(headers)

    body = b"".join(wsgi.application({
        "REQUEST_METHOD": method, "PATH_INFO": path, "QUERY_STRING": query,
    }, start_response))
    return captured["status"], captured["headers"], body


class ReleaseWsgiTests(unittest.TestCase):
    def test_landing_and_api_have_security_headers(self):
        status, headers, body = request("/")
        self.assertEqual(status, "200 OK")
        self.assertIn("자격증 탐색기".encode(), body)
        self.assertIn("script-src 'self'", headers["Content-Security-Policy"])
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(headers["Cache-Control"], "no-store")
        status, headers, _ = request("/app.js")
        self.assertEqual(status, "200 OK")
        self.assertEqual(headers["Cache-Control"], "no-store")
        status, headers, body = request("/api/health")
        self.assertEqual(status, "200 OK")
        self.assertEqual(json.loads(body)["status"], "ok")
        self.assertEqual(headers["Cache-Control"], "no-store")

    def test_private_database_and_source_files_are_not_served(self):
        for path in ("/../catalog.sqlite3", "/catalog.sqlite3", "/raw/pqi_current_20261127.json"):
            status, _, _ = request(path)
            self.assertEqual(status, "404 Not Found")

    def test_only_read_methods_and_head_has_no_body(self):
        status, headers, _ = request("/api/health", method="POST")
        self.assertEqual(status, "405 Method Not Allowed")
        self.assertEqual(headers["Allow"], "GET, HEAD")
        status, headers, body = request("/api/health", method="HEAD")
        self.assertEqual(status, "200 OK")
        self.assertEqual(body, b"")
        self.assertGreater(int(headers["Content-Length"]), 0)

    def test_qualification_detail_uses_shared_api(self):
        status, _, body = request("/api/qualifications/P%3A2013-2064")
        self.assertEqual(status, "200 OK")
        detail = json.loads(body)
        self.assertEqual(detail["qualification"]["id"], "P:2013-2064")
        self.assertEqual(
            detail["qualification"]["pqi_registration_url"],
            "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=10844",
        )
        self.assertEqual(
            detail["qualification"]["schedule_lookup"]["registration_url"],
            detail["qualification"]["pqi_registration_url"],
        )

    def test_korean_qualification_id_from_wsgi_path(self):
        path = "/api/qualifications/NP:공인노무사".encode("utf-8").decode("latin-1")
        status, _, body = request(path)
        self.assertEqual(status, "200 OK")
        self.assertEqual(json.loads(body)["qualification"]["name"], "공인노무사")


if __name__ == "__main__":
    unittest.main()
