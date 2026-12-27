"""The privacy audit must pass on the repository and must catch what it is for.

The values planted here are made up. They are put together at run time, so
that this file itself stays clean, and they are only ever written to a
temporary folder outside the repository.
"""

from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from . import program

ROOT = program.ROOT
AUDIT = ROOT / "scripts" / "audit_no_secrets.py"

# Made-up values of the kinds a private working copy holds.
HOME_LAN = ".".join(["192", "168", "7", "23"])
CARRIER_NAT = ".".join(["100", "101", "12", "9"])
PUBLIC = ".".join(["8", "8", "4", "4"])
DOCUMENTATION = ".".join(["192", "0", "2", "10"])
MAC_HOME = "/" + "Users" + "/someone/notes"
LINUX_HOME = "/" + "home" + "/someone/notes"
WINDOWS_HOME = "C:" + "\\" + "Users" + "\\" + "someone"
HARDWARE = "D4:3A:2C" + ":11:22:33"
LOCAL_HOST = "den-pc" + "." + "local"
TS_HOST = "den-pc.tail1234" + "." + "ts.net"
ACCOUNT = "someone" + "@" + "den-pc.example-home.net"
IPV6 = "fd12:3456:789a" + ":1::20"
IPV6_DOCUMENTATION = "2001:db8" + "::20"


def _copy(tmp_path: Path) -> Path:
    """Return a copy of the audit in a folder of its own, with one clean file."""
    scripts = tmp_path / "repo" / "scripts"
    scripts.mkdir(parents=True)
    shutil.copy(AUDIT, scripts / AUDIT.name)
    (tmp_path / "repo" / "README.md").write_text("Nothing private here.\n", encoding="utf-8")
    return tmp_path / "repo"


def _run(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-B", str(repo / "scripts" / AUDIT.name), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def test_the_repository_passes() -> None:
    result = _run(ROOT)
    assert result.returncode == 0, result.stderr
    assert "AUDIT PASSED" in result.stdout


def test_a_clean_copy_passes(tmp_path: Path) -> None:
    result = _run(_copy(tmp_path))
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    ("planted", "label"),
    [
        ("mqtt_host = " + HOME_LAN, "IPv4 address"),
        ("ssh to " + CARRIER_NAT + " first", "IPv4 address"),
        ("the resolver at " + PUBLIC + ".", "IPv4 address"),
        ("see " + MAC_HOME, "home path"),
        ("see " + LINUX_HOME, "home path"),
        ("copied to " + WINDOWS_HOME, "home path"),
        ("the adapter is " + HARDWARE, "Hardware address"),
        ("the adapter is " + HARDWARE.replace(":", "-").lower(), "Hardware address"),
        ("ping " + LOCAL_HOST, "host name"),
        ("ping " + TS_HOST, "host name"),
        ("scp file " + ACCOUNT + ":", "Account at a host"),
        ("the broker at " + IPV6, "IPv6 address"),
        ("-----BEGIN " + "RSA PRIVATE KEY-----", "PEM"),
        ("at 40.7" + "1234, -74.0" + "0567", "Latitude/longitude"),
    ],
)
def test_it_finds(tmp_path: Path, planted: str, label: str) -> None:
    repo = _copy(tmp_path)
    (repo / "notes.md").write_text("A line.\n" + planted + "\n", encoding="utf-8")
    result = _run(repo)
    assert result.returncode == 1, planted
    assert "notes.md:2" in result.stderr
    assert label in result.stderr


@pytest.mark.parametrize(
    "allowed",
    [
        "mqtt_host = homeassistant.local",
        "ha_url = http://homeassistant.local:8123",
        "joints_udp_host = " + DOCUMENTATION,
        "an address such as " + IPV6_DOCUMENTATION,
        "csc.exe of v4.0.30319, SDK 2.0.1410.19000",
        "version 1.2.3.4.5 is not an address",
        "at 12:34:56 and for 00:00:30",
        "uses: actions/checkout@v7",
        "write to someone@example.com",
        "the placeholder aa:bb:cc:00:11:22",
        "C:\\Windows\\Microsoft.NET\\Framework64\\v4.0.30319\\csc.exe",
    ],
)
def test_it_allows(tmp_path: Path, allowed: str) -> None:
    repo = _copy(tmp_path)
    (repo / "notes.md").write_text(allowed + "\n", encoding="utf-8")
    result = _run(repo)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "name",
    ["Kinect2Ha.exe", "Microsoft.Kinect.dll", "events-2026-01-01.jsonl", "kinect2ha.log",
     "kinect2ha.conf", "mqtt_creds.txt", "ha_token.txt", "server.pem"],
)  # fmt: skip
def test_it_refuses_files_that_must_not_be_published(tmp_path: Path, name: str) -> None:
    repo = _copy(tmp_path)
    (repo / name).write_text("x\n", encoding="utf-8")
    result = _run(repo)
    assert result.returncode == 1
    assert name in result.stderr


def _values(tmp_path: Path, *values: str) -> str:
    path = tmp_path / "private-values.txt"
    path.write_text("# a comment\n\n" + "\n".join(values) + "\n", encoding="utf-8")
    return str(path)


@pytest.mark.parametrize(
    ("value", "line"),
    [
        ("den-pc", "the name is DEN-PC here"),
        ("zq", "C:\\zq\\logs"),
        ("zq", "topic zq/kinect/state"),
        ("zq", "id zq_kinect2ha_bodies"),
        ("zq", "written by ZQ."),
        ("2.75", "sensor_height_m = 2.75"),
        ("2.75", "the sensor is at 2.75."),
        ("-3.21", "zone_desk = 1.00,2.00,-3.21,0.50"),
        ("1.0,2.0,-3.0,4.0", "zone_bed = 1.0, 2.0, -3.0, 4.0"),
        ("0a1b2c3d4e5f", "the adapter " + ":".join(["0a", "1b", "2c", "3d", "4e", "5f"]) + " up"),
        ("mallory", "hello Mallorys house"),
    ],
)
def test_it_finds_a_private_value(tmp_path: Path, value: str, line: str) -> None:
    repo = _copy(tmp_path)
    (repo / "notes.md").write_text(line + "\n", encoding="utf-8")
    result = _run(repo, "--private-values", _values(tmp_path, value))
    assert result.returncode == 1, line
    assert "notes.md:1: matched a private value" in result.stderr
    # The value itself is not printed.
    assert value not in result.stderr.lower()


@pytest.mark.parametrize(
    ("value", "line"),
    [
        ("zq", "an azqa word and zq2 and 1zq"),
        ("2.75", "values 12.75 and 2.750 and 2.75.1"),
        ("-1.45", "between 1.15-1.45 m"),
        ("64.0", "len % 64 and 164.0"),
        ("dove", "dovetail"),
    ],
)
def test_it_leaves_alone_what_only_looks_like_one(tmp_path: Path, value: str, line: str) -> None:
    repo = _copy(tmp_path)
    (repo / "notes.md").write_text(line + "\n", encoding="utf-8")
    result = _run(repo, "--private-values", _values(tmp_path, value))
    assert result.returncode == 0, result.stderr


def test_the_copyright_line_may_name_the_owner(tmp_path: Path) -> None:
    repo = _copy(tmp_path)
    (repo / "LICENSE").write_text(
        "MIT License\n\nCopyright (c) 2026 Mallory Example\n", encoding="utf-8"
    )
    values = _values(tmp_path, "mallory")
    assert _run(repo, "--private-values", values).returncode == 0
    # Anywhere else the name is found, in LICENSE too.
    (repo / "LICENSE").write_text(
        "MIT License\n\nCopyright (c) 2026 Mallory Example\nThanks, Mallory.\n", encoding="utf-8"
    )
    result = _run(repo, "--private-values", values)
    assert result.returncode == 1
    assert "LICENSE:4" in result.stderr


def test_the_private_values_file_must_be_outside(tmp_path: Path) -> None:
    repo = _copy(tmp_path)
    inside = repo / "private-values.txt"
    inside.write_text("den-pc\n", encoding="utf-8")
    result = _run(repo, "--private-values", str(inside))
    assert result.returncode == 2
    assert "outside the repository" in result.stderr


def test_it_says_when_no_private_values_are_given(tmp_path: Path) -> None:
    result = _run(_copy(tmp_path))
    assert "only generic patterns are checked" in result.stderr


def test_ignored_files_are_not_read_in_a_git_work_tree(tmp_path: Path) -> None:
    """What .gitignore keeps out is not published, so a local build does not fail the audit."""
    if shutil.which("git") is None:
        pytest.skip("git is not installed")
    repo = _copy(tmp_path)
    (repo / ".gitignore").write_text("*.exe\nkinect2ha.conf\n", encoding="utf-8")
    (repo / "Kinect2Ha.exe").write_text("x\n", encoding="utf-8")
    (repo / "kinect2ha.conf").write_text("mqtt_host = " + HOME_LAN + "\n", encoding="utf-8")
    assert _run(repo).returncode == 1
    subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
    assert _run(repo).returncode == 0
    (repo / "notes.md").write_text("mqtt_host = " + HOME_LAN + "\n", encoding="utf-8")
    assert _run(repo).returncode == 1
