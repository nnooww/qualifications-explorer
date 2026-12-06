"""Fetch the checked public release into the Docker build context."""

from __future__ import annotations

import hashlib
import shutil
import tempfile
from time import sleep
from pathlib import Path, PurePosixPath
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZipFile


# Keep the release name, tag, and digest together. Changing this file also
# invalidates Docker's cached download layer for each published release.
RELEASE = "qualifications-web-20261206-164531-0e1397"
URL = (
    "https://github.com/nnooww/qualifications-explorer/releases/"
    f"download/v0.2.31/{RELEASE}.zip"
)
SHA256 = "e546e88db22caf0d81c9b2c0723f3f4c86b41b17f1bbc3f29cf0424c509435d6"
DESTINATION = Path("/app")


def open_release(request: Request):
    for attempt in range(8):
        try:
            return urlopen(request, timeout=60)
        except HTTPError as error:
            if error.code != 404 or attempt == 7:
                raise
            sleep(15)


def main() -> None:
    request = Request(URL, headers={"User-Agent": "qualifications-explorer-build"})
    with tempfile.TemporaryDirectory() as temporary:
        archive = Path(temporary) / "release.zip"
        digest = hashlib.sha256()
        with open_release(request) as response, archive.open("wb") as output:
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
