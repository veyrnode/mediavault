"""Collect license files for the Python distribution and bundled packages."""

import importlib.metadata
import re
import shutil
import sys
from pathlib import Path


def collect(destination: Path) -> None:
    destination.mkdir(parents=True)
    packages = sorted(importlib.metadata.distributions(), key=lambda p: p.metadata["Name"].lower())
    inventory = []
    for package in packages:
        name = package.metadata["Name"]
        if not name or not re.fullmatch(r"[a-zA-Z0-9._-]+", name) or name.lower() == "mutagen":
            continue
        inventory.append(f"{name}=={package.version}")
        for file in package.files or ():
            if not re.match(r"^(LICENSE|COPYING|NOTICE|COPYRIGHT|AUTHORS)(?:[._-]|$)", file.name, re.I):
                continue
            source = Path(package.locate_file(file))
            if source.is_file():
                target = destination.joinpath(name, *file.parts)
                if not target.resolve().is_relative_to(destination.resolve()):
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)

    python_license = Path(sys.base_prefix) / "LICENSE.txt"
    if not python_license.is_file():
        raise SystemExit("The base Python installation must contain LICENSE.txt.")
    shutil.copyfile(python_license, destination / "Python-LICENSE.txt")
    for license_file in Path(sys.base_prefix, "tcl").glob("*/license.terms"):
        shutil.copyfile(license_file, destination / f"{license_file.parent.name}-license.terms")
    # certifi's Mozilla root bundle is distributed under MPL 2.0.
    certifi_version = importlib.metadata.version("certifi")
    (destination / "SOURCES.txt").write_text(
        f"certifi {certifi_version} (including cacert.pem) source archive:\n"
        f"https://pypi.org/project/certifi/{certifi_version}/#files\n", encoding="utf-8"
    )
    (destination / "build-environment.txt").write_text(
        f"Python {sys.version.split()[0]}\n" + "\n".join(inventory) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    collect(Path(sys.argv[1]))
