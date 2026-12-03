"""Fetch the checked public release into the Docker build context."""

from __future__ import annotations

import hashlib
import shutil
import tempfile
from pathlib import Path, PurePosixPath
from urllib.request import Request, urlopen
from zipfile import ZipFile


RELEASE = "qualifications-web-ui-20261203-093652-fe381b"
URL = (
    "https://github.com/nnooww/qualifications-explorer/releases/"
    f"download/v0.1.0/{RELEASE}.zip"
)
SHA256 = "9c3b79baced552e98e4a586a6e33372f0bf1353efc9d8cfa463dbb724780617d"
DESTINATION = Path("/app")


def main() -> None:
    request = Request(URL, headers={"User-Agent": "qualifications-explorer-build"})
    with tempfile.TemporaryDirectory() as temporary:
        archive = Path(temporary) / "release.zip"
        digest = hashlib.sha256()
        with urlopen(request, timeout=60) as response, archive.open("wb") as output:
            while chunk := response.read(1024 * 1024):
                digest.update(chunk)
                output.write(chunk)
        if digest.hexdigest() != SHA256:
            raise SystemExit("Release checksum mismatch")

        with ZipFile(archive) as contents:
            members = contents.infolist()
            for member in members:
                parts = PurePosixPath(member.filename).parts
                if not parts or parts[0] != RELEASE or ".." in parts:
                    raise SystemExit("Unexpected path in release archive")
            for member in members:
                parts = PurePosixPath(member.filename).parts[1:]
                if not parts:
                    continue
                target = DESTINATION.joinpath(*parts)
                if member.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with contents.open(member) as source, target.open("wb") as output:
                        shutil.copyfileobj(source, output)

    if not (DESTINATION / "catalog.sqlite3").is_file():
        raise SystemExit("Release catalog is missing")
    if not (DESTINATION / "web" / "serve_release.py").is_file():
        raise SystemExit("Release server is missing")


if __name__ == "__main__":
    main()
