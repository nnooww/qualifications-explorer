"""Run the read-only web app with Waitress behind an HTTPS reverse proxy."""

from __future__ import annotations

import os
import sys

from waitress import serve

from server import DATABASE, PUBLIC
from wsgi import application


def main() -> None:
    if not DATABASE.is_file() or not PUBLIC.is_dir():
        raise SystemExit("Release data or frontend files are missing")
    if not os.environ.get("DATA_GO_KR_SERVICE_KEY"):
        raise SystemExit("Set DATA_GO_KR_SERVICE_KEY on the server before starting")
    host = os.environ.get("QUALIFICATIONS_HOST", "127.0.0.1")
    try:
        port = int(os.environ.get("PORT", "8080"))
    except ValueError as exc:
        raise SystemExit("PORT must be a number") from exc
    if not 1 <= port <= 65535:
        raise SystemExit("PORT must be between 1 and 65535")
    print(f"Qualifications service listening on {host}:{port}", file=sys.stderr, flush=True)
    serve(application, host=host, port=port, threads=8, expose_tracebacks=False)


if __name__ == "__main__":
    main()
