"""Prints the licences of everything in the image that Tourtape reuses, or fails if one is missing.

Run while the image is built: python licences/collect.py [FOLDER], where the folder holds the
installed packages. The texts come from the packages themselves. What they leave out is in this
folder, in files named <package>--<what it contains>.txt.
"""

import re
import sys
import sysconfig
from importlib.metadata import Distribution, distributions
from pathlib import Path

HERE = Path(__file__).parent
STATIC = HERE.parent / "tourtape" / "static"
LICENCE = re.compile(r"licen[cs]e|copying", re.IGNORECASE)
NOTICE = re.compile(r"notice|authors|copyright", re.IGNORECASE)  # Not enough by itself.

# Packages with compiled code can contain libraries of others that they don't mention.
# Someone looked at these, for x86-64 and for ARM. If there is such a library, its licence is in
# this folder.
COMPILED = {"argon2-cffi-bindings", "cffi", "markupsafe"}

# Python itself contains such libraries too, and its own licence doesn't list them. Its
# documentation does, but not all of them: see Misc/sbom.spdx.json in its source.
PYTHON = (3, 14)


def main() -> None:
    folder = sys.argv[1] if len(sys.argv) > 1 else sysconfig.get_path("purelib")
    packages = sorted(distributions(path=[folder]), key=lambda package: name_of(package))
    problems = [] if packages else [f"There are no packages in {folder}."]
    parts = [("Python", read(Path(sysconfig.get_path("stdlib")) / "LICENSE.txt"))]
    parts += inside("python")
    if sys.version_info[:2] != PYTHON:
        found = ".".join(map(str, sys.version_info[:2]))
        problems.append(
            f"This is Python {found}. Look for libraries that are new in it, replace the files "
            "python--*.txt in this folder, and then change PYTHON."
        )

    for package in packages:
        name = name_of(package)
        parts.append((f"{name} {package.version}", licence_of(package)))
        compiled = any(file.suffix in (".so", ".dylib", ".pyd") for file in package.files or [])
        if compiled and name not in COMPILED:
            problems.append(
                f"{name} has compiled code. Look for libraries of others in it, add their "
                "licences to this folder, and then add the package to COMPILED."
            )
        parts += inside(name)

    for file in sorted([*STATIC.glob("*.min.js"), *STATIC.glob("*.woff2")]):
        name, _, version = re.sub(r"\.(min\.js|woff2)$", "", file.name).rpartition("-")
        parts.append((f"{name} {version}", read(STATIC / f"{name}-LICENSE")))

    problems += [f"{title} has no licence text." for title, text in parts if not text]
    if problems:
        raise SystemExit("\n".join(problems))
    print("Tourtape contains the software below. Each part keeps its own licence.")
    print("The licences of the Debian packages are in /usr/share/doc/<package>/copyright.")
    for title, text in parts:
        line = "=" * 80
        print(f"\n{line}\n{title}\n{line}\n\n{text}")


def name_of(package: Distribution) -> str:
    return re.sub(r"[-_.]+", "-", package.name).lower()


def inside(name: str) -> list[tuple[str, str]]:
    """What this folder has about libraries that are contained in another."""
    files = sorted(HERE.glob(f"{name}--*.txt"))
    return [(f"{file.stem.partition('--')[2]}, in {name}", read(file)) for file in files]


def licence_of(package: Distribution) -> str:
    licences, notices = [], []
    for file in sorted(package.files or []):
        path = "/".join(file.parts[1:])
        if not file.parts[0].endswith(".dist-info"):
            continue
        for names, texts in ((LICENCE, licences), (NOTICE, notices)):
            if names.search(path):
                if text := read(Path(package.locate_file(file))):
                    texts.append(f"--- {path}\n\n{text}")
                break
    return "\n\n".join(licences + notices) if licences else ""


def read(file: Path) -> str:
    return file.read_text(encoding="utf-8", errors="replace").strip() if file.is_file() else ""


if __name__ == "__main__":
    main()
