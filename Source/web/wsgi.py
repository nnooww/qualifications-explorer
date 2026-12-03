"""Read-only WSGI entry point for a public deployment behind HTTPS."""

from __future__ import annotations

import json
import logging
from http import HTTPStatus
from urllib.parse import parse_qs

from server import PUBLIC, api_payload


STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}
SECURITY_HEADERS = [
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "strict-origin-when-cross-origin"),
    ("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; "
     "connect-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; "
     "frame-ancestors 'none'"),
]


def _respond(start_response, status: HTTPStatus, body: bytes, content_type: str,
             *, head: bool = False, cache_control: str = "no-store"):
    headers = [
        ("Content-Type", content_type),
        ("Content-Length", str(len(body))),
        ("Cache-Control", cache_control),
        *SECURITY_HEADERS,
    ]
    start_response(f"{status.value} {status.phrase}", headers)
    return [b"" if head else body]


def _json(start_response, status: HTTPStatus, payload: dict, *, head: bool = False):
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return _respond(start_response, status, body, "application/json; charset=utf-8", head=head)


def application(environ, start_response):
    method = environ.get("REQUEST_METHOD", "GET")
    head = method == "HEAD"
    if method not in {"GET", "HEAD"}:
        body = b"Method Not Allowed"
        start_response("405 Method Not Allowed", [
            ("Content-Type", "text/plain; charset=utf-8"),
            ("Content-Length", str(len(body))),
            ("Allow", "GET, HEAD"),
            *SECURITY_HEADERS,
        ])
        return [body]

    path = environ.get("PATH_INFO", "") or "/"
    # PEP 3333 transports URL path bytes through Latin-1. Recover UTF-8 IDs.
    try:
        path = path.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        pass
    if path.startswith("/api/"):
        try:
            status, payload = api_payload(path, parse_qs(environ.get("QUERY_STRING", ""),
                                                         keep_blank_values=True))
        except ValueError as exc:
            return _json(start_response, HTTPStatus.BAD_REQUEST, {"error": str(exc)}, head=head)
        except Exception:
            logging.exception("API request failed")
            return _json(start_response, HTTPStatus.INTERNAL_SERVER_ERROR,
                         {"error": "Internal server error"}, head=head)
        return _json(start_response, status, payload, head=head)

    static = STATIC_FILES.get(path)
    if static is None:
        return _respond(start_response, HTTPStatus.NOT_FOUND, b"Not Found",
                        "text/plain; charset=utf-8", head=head)
    filename, content_type = static
    try:
        body = (PUBLIC / filename).read_bytes()
    except OSError:
        logging.exception("Static file unavailable: %s", filename)
        return _respond(start_response, HTTPStatus.INTERNAL_SERVER_ERROR,
                        b"Static file unavailable", "text/plain; charset=utf-8", head=head)
    # These filenames are reused across releases, so a browser must fetch the new UI.
    return _respond(start_response, HTTPStatus.OK, body, content_type, head=head)
