"""The licences that go into the image, and that none can be missing."""

import re
import subprocess
import sys

import pytest

from tests.harness import ROOT


def collect(packages) -> subprocess.CompletedProcess:
    command = [sys.executable, ROOT / "licences/collect.py", packages]
    return subprocess.run(command, capture_output=True, text=True)


@pytest.fixture
def add_package(tmp_path):
    """Installs a made-up package, as pip would leave it."""

    def add(name: str, files: dict[str, str], declared: str = "") -> None:
        info = f"{name}-1.0.dist-info"
        files = {
            f"{info}/METADATA": f"Metadata-Version: 2.4\nName: {name}\nVersion: 1.0\n{declared}",
            **files,
        }
        for path, text in files.items():
            (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / path).write_text(text)
        record = "".join(f"{path},,\n" for path in [*files, f"{info}/RECORD"])
        (tmp_path / info / "RECORD").write_text(record)

    return add


def test_the_licences_of_all_that_is_reused_are_collected():
    installed = subprocess.run(
        [sys.executable, "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
        capture_output=True,
        text=True,
    ).stdout.strip()

    result = collect(installed)

    assert result.returncode == 0, result.stderr
    titles = {title.lower() for title in re.findall(r"^=+\n(.+)\n=+$", result.stdout, re.M)}
    needed = re.findall(r"^([\w-]+)==(\S+)", (ROOT / "requirements.txt").read_text(), re.M)
    assert len(needed) > 10
    assert {f"{name} {version}" for name, version in needed} <= titles
    assert {"python", "htmx 2.0.11", "libffi, in cffi"} <= titles
    assert {"figtree 2.002", "permanent-marker 1.001"} <= titles
    assert "libargon2, in argon2-cffi-bindings" in titles
    assert {"incorporated-software, in python", "hacl-star, in python"} <= titles
    for words in (
        "Copyright © 2019, [Encode OSS Ltd]",  # httpcore2
        "Zero-Clause BSD",
        "Anthony Green, Red Hat",
        "Daniel Dinu, Dmitry Khovratovich",
        "PYTHON SOFTWARE FOUNDATION LICENSE",
        "The Figtree Project Authors",
        "SIL OPEN FONT LICENSE Version 1.1",
        "by Font Diner, Inc.",  # Permanent Marker
        # What is built into Python itself.
        "Clark Cooper",  # expat
        "Microsoft Corporation, Daan Leijen",  # mimalloc
        "Stefan Krah",  # libmpdec
        "HACL* Contributors",
    ):
        assert words in result.stdout


def test_a_package_without_its_licence_stops_the_build(tmp_path, add_package):
    add_package("good", {"good-1.0.dist-info/licenses/LICENSE": "Do what you like."})
    assert collect(tmp_path).returncode == 0

    add_package("bad", {"bad/__init__.py": ""}, declared="License: MIT\n")
    add_package("credits", {"credits-1.0.dist-info/AUTHORS": "Sample Author"})
    add_package("empty", {"empty-1.0.dist-info/licenses/LICENSE": " \n"})
    result = collect(tmp_path)

    assert result.returncode == 1
    assert "bad 1.0" not in result.stdout
    for name in ("bad", "credits", "empty"):
        assert f"{name} 1.0 has no licence text" in result.stderr
    assert "good" not in result.stderr


def test_a_new_package_with_compiled_code_has_to_be_looked_at(tmp_path, add_package):
    licence = {"fast-1.0.dist-info/licenses/LICENSE": "Do what you like."}
    add_package("fast", {"fast/_fast.abi3.so": "", **licence})

    result = collect(tmp_path)

    assert result.returncode == 1
    assert "fast has compiled code" in result.stderr


def test_a_new_version_of_python_has_to_be_looked_at():
    """Other software can be built into it. A patch release is compared in the checks."""
    script = ROOT / "licences/collect.py"
    pretend = f"import runpy, sys; sys.version_info = (3, 15, 0); runpy.run_path({str(script)!r}, "
    result = subprocess.run(
        [sys.executable, "-c", pretend + "run_name='__main__')"], capture_output=True, text=True
    )
    assert result.returncode == 1
    assert "Python 3.15" in result.stderr
