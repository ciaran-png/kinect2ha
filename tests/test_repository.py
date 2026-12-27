"""The repository as a whole: version, licence, what is kept out, and wording."""

import re
import subprocess

import pytest

from . import program

ROOT = program.ROOT
SKIPPED_DIRS = {".git", "__pycache__", ".pytest_cache", ".ruff_cache", ".venv", "venv"}


def _files() -> list:
    """Return the files of the repository that would be published."""
    try:
        listed = subprocess.run(
            ["git", "-C", str(ROOT), "ls-files", "-z", "--cached", "--others",
             "--exclude-standard"],
            capture_output=True, check=True,
        ).stdout.decode("utf-8").split("\0")  # fmt: skip
        files = [ROOT / name for name in listed if name and (ROOT / name).is_file()]
    except (OSError, subprocess.CalledProcessError):
        files = []
    if not files:
        files = [
            path
            for path in ROOT.rglob("*")
            if path.is_file() and not SKIPPED_DIRS & set(path.relative_to(ROOT).parts)
        ]
    return sorted(files)


FILES = _files()
TEXTS = {path.relative_to(ROOT).as_posix(): path.read_text(encoding="utf-8") for path in FILES}


def test_the_files_of_the_repository() -> None:
    """What is published, and nothing else at the top."""
    top = {name.split("/")[0] for name in TEXTS}
    assert top == {
        ".gitattributes", ".github", ".gitignore", "CHANGELOG.md", "LICENSE", "README.md",
        "build.cmd", "docs", "examples", "kinect2ha.conf.example", "pyproject.toml",
        "requirements_test.txt", "run.cmd", "scripts", "selftest", "src", "tests",
    }  # fmt: skip
    for name in (
        "src/Kinect2Ha.cs",
        "selftest/TravelProbe.cs",
        "selftest/gen_probe.py",
        "examples/home-assistant/kinect.yaml",
        "docs/images/room-frame.svg",
        "scripts/audit_no_secrets.py",
        "tests/stubs/Microsoft.Kinect.Stub.cs",
        ".github/workflows/ci.yml",
    ):
        assert name in TEXTS, name


def test_the_changelog_starts_with_the_version_in_the_source() -> None:
    headings = re.findall(r"^## (\S+), (\d{4}-\d{2}-\d{2})$", TEXTS["CHANGELOG.md"], re.M)
    assert headings, "no version heading in CHANGELOG.md"
    assert headings[0][0] == program.version()
    assert headings[-1][0] == "0.1.0"
    versions = [version for version, _ in headings]
    assert len(set(versions)) == len(versions)


def test_the_version_is_named_where_it_is_quoted() -> None:
    version = program.version()
    assert "kinect2ha " + version in TEXTS["CHANGELOG.md"]
    assert "Version " + version in TEXTS["README.md"]
    assert "Version " + version in TEXTS["docs/tested.md"]


def test_the_licence() -> None:
    lines = TEXTS["LICENSE"].splitlines()
    assert lines[0] == "MIT License"
    # The name is put together here: the audit's private values may hold it, and the
    # copyright line of LICENSE is the one place it is meant to be.
    assert lines[2] == "Copyright (c) 2026 " + "Ciar\u00e1n" + " " + "Trev" + "ino"
    assert sum(line.startswith("Copyright") for line in lines) == 1
    assert "[MIT](LICENSE)" in TEXTS["README.md"]


def test_no_binaries_and_none_of_microsofts_files() -> None:
    for name in TEXTS:
        assert not name.lower().endswith((".dll", ".exe", ".msi", ".pdb", ".zip")), name
    names = {name.rsplit("/", 1)[-1].lower() for name in TEXTS}
    assert "microsoft.kinect.dll" not in names
    stub = TEXTS["tests/stubs/Microsoft.Kinect.Stub.cs"]
    assert "NOT Microsoft's Microsoft.Kinect assembly" in stub


@pytest.mark.parametrize(
    "name",
    [
        "kinect2ha.conf",
        "mqtt_creds.txt",
        "ha_token.txt",
        "Kinect2Ha.exe",
        "Microsoft.Kinect.dll",
        "build/Kinect.Stub.dll",
        "events/events-2026-01-01.jsonl",
        "logs/kinect2ha.log",
        "kinect2ha.heartbeat",
    ],
)
def test_git_ignores_what_must_stay_on_the_pc(name: str) -> None:
    if not (ROOT / ".git").exists():
        pytest.skip("not a git work tree")
    result = subprocess.run(
        ["git", "-C", str(ROOT), "check-ignore", "-q", "--no-index", name], check=False
    )
    assert result.returncode == 0, name + " is not ignored"


def test_git_keeps_the_example_config() -> None:
    if not (ROOT / ".git").exists():
        pytest.skip("not a git work tree")
    for name in ("kinect2ha.conf.example", "src/Kinect2Ha.cs", "build.cmd"):
        result = subprocess.run(
            ["git", "-C", str(ROOT), "check-ignore", "-q", "--no-index", name], check=False
        )
        assert result.returncode == 1, name + " is ignored"


def test_command_files_get_windows_line_endings() -> None:
    assert "*.cmd text eol=crlf" in TEXTS[".gitattributes"].splitlines()


@pytest.mark.parametrize(
    "name", ["src/Kinect2Ha.cs", "selftest/TravelProbe.cs", "tests/stubs/Microsoft.Kinect.Stub.cs"]
)
def test_the_csharp_is_what_the_in_box_compiler_takes(name: str) -> None:
    """C# 5: no string interpolation, no ?. and no nameof, and no => at all."""
    code = "\n".join(program.strip_comment(line) for line in TEXTS[name].splitlines())
    assert '$"' not in code
    without_strings = program.without_literals(code)
    assert "?." not in without_strings
    assert "=>" not in without_strings
    assert not re.search(r"\bnameof\s*\(", without_strings)
    assert not re.search(r"\bis\s+not\b|\bout\s+var\b|\bswitch\s*\{", without_strings)
    assert "/*" not in without_strings
    assert without_strings.count("{") == without_strings.count("}")
    assert without_strings.count("(") == without_strings.count(")")


def test_the_source_is_plain_ascii() -> None:
    for name in ("src/Kinect2Ha.cs", "selftest/TravelProbe.cs", "build.cmd", "run.cmd"):
        assert TEXTS[name].isascii(), name


def test_the_command_files_use_no_folder_of_their_own() -> None:
    """Paths are relative to the folder the files are in."""
    run = TEXTS["run.cmd"]
    assert 'cd /d "%~dp0"' in run and 'cd /d "%~dp0"' in TEXTS["build.cmd"]
    assert re.findall(r"[A-Z]:\\[A-Za-z]+", run) == []
    assert "src\\Kinect2Ha.cs" in TEXTS["build.cmd"]
    assert "mqtt_creds.txt" in TEXTS["build.cmd"]


# ---------------------------------------------------------------- wording

# Put together here so that this file does not hold the words itself.
_AVOIDED = [
    "le" + "ak", "vulnerab" + "ilit", "expl" + "oit", "ha" + "ck", "cra" + "ck",
    "byp" + "ass", "reverse" + "[- ]?engineer", "clean" + "[- ]?room",
    "subscription" + "[- ]?free",
]  # fmt: skip
_AUTHORSHIP = [
    "co-authored" + "-by", "generated " + "with", r"\bA" + r"I\b", r"\bage" + r"nts?\b",
    "clau" + "de", "anthr" + "opic", "chat" + "gpt", "copi" + "lot",
    "language " + "model", r"\bL" + r"LM\b",
]  # fmt: skip


@pytest.mark.parametrize("name", sorted(TEXTS))
def test_wording(name: str) -> None:
    text = TEXTS[name]
    for pattern in _AVOIDED:
        assert not re.search(pattern, text, re.IGNORECASE), f"{name}: {pattern}"
    for pattern in _AUTHORSHIP:
        flags = 0 if pattern.startswith(r"\bA") or pattern.startswith(r"\bL") else re.IGNORECASE
        assert not re.search(pattern, text, flags), f"{name}: {pattern}"
