#!/usr/bin/env python3
"""Pre-publish privacy audit for kinect2ha.

Exits with status 1 if any file of this repository contains:

1. A build output, an installer, a log or a key file (.exe, .dll, .msi, .jsonl,
   .log, .pem, ...), or one of the files that hold a user's own settings and
   passwords (kinect2ha.conf, mqtt_creds.txt, ha_token.txt). The repository
   ships no binaries and none of Microsoft's files.
2. An image with metadata (JPEG EXIF/XMP/IPTC/comment, PNG text/EXIF/time/ICC).
3. A home folder path, a PEM header or a latitude/longitude pair.
4. A network address: an IPv4 or IPv6 address outside the ranges reserved for
   documentation, a host name on a local or private domain other than the
   name Home Assistant gives itself, or an account at a host (user@host).
5. A hardware address outside the placeholder ranges, in colon or hyphen
   notation.
6. Any value listed in the file given with --private-values.

Inside a git work tree the files checked are the ones git tracks or would add;
what .gitignore keeps out (a build, a config with real values) is not
published and is not read. Outside one, every file under the folder is checked.
"""

import argparse
import os
from pathlib import Path
import re
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_SUFFIXES = {
    ".exe", ".dll", ".msi", ".pdb", ".zip", ".7z", ".bin",
    ".pem", ".crt", ".key", ".der", ".p12", ".pfx", ".token",
    ".jsonl", ".log", ".heartbeat", ".pcap", ".pcapng",
}  # fmt: skip
# A user's own settings and passwords: see .gitignore.
FORBIDDEN_NAMES = {"kinect2ha.conf", "mqtt_creds.txt", "ha_token.txt"}
UNSUPPORTED_IMAGE_SUFFIXES = {".webp", ".gif", ".bmp", ".tiff", ".heic"}

# The name a Home Assistant installation answers to unless it was changed. It
# is the default of mqtt_host and ha_url and says nothing about anyone's network.
ALLOWED_HOSTS = {"homeassistant.local"}
# Domains reserved for examples.
ALLOWED_MAIL_DOMAINS = ("example.com", "example.org", "example.net")
# Placeholder hardware addresses for documentation.
ALLOWED_ADDRESSES = {"00:00:00:00:00:00", "00:00:00:00:00:01"}
ALLOWED_ADDRESS_PREFIXES = ("aa:bb:cc:", "00:00:5e:00:53:")

TEXT_PATTERNS = [
    (
        "Local user home path",
        re.compile(
            r"(/Users/[A-Za-z0-9._-]+|/home/[A-Za-z0-9._-]+|[A-Za-z]:\\Users\\[A-Za-z0-9._-]+)"
        ),
    ),
    ("PEM certificate or private key", re.compile(r"-----BEGIN [A-Z0-9 ]+-----")),
    (
        "Latitude/longitude pair",
        re.compile(r"[-+]?\d{1,2}\.\d{4,}\s*,\s*[-+]?\d{1,3}\.\d{4,}"),
    ),
]

# Four groups of one to three digits, not part of a longer run of dotted
# numbers (a version such as 2.0.1410.19000 or 1.2.3.4.5 is not an address).
IPV4_RE = re.compile(
    r"(?<![0-9])(?<![0-9]\.)(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?!\.?[0-9])"
)
# TEST-NET-1, TEST-NET-2 and TEST-NET-3 (RFC 5737).
IPV4_DOCUMENTATION = ((192, 0, 2), (198, 51, 100), (203, 0, 113))

IPV6_RE = re.compile(
    r"(?<![0-9a-f:])("
    r"(?:[0-9a-f]{1,4}:){1,7}:(?:[0-9a-f]{1,4}(?::[0-9a-f]{1,4}){0,6})?"
    r"|(?:[0-9a-f]{1,4}:){3,7}[0-9a-f]{1,4}"
    r")(?![0-9a-f:])",
    re.IGNORECASE,
)
# The prefix reserved for documentation (RFC 3849).
IPV6_DOCUMENTATION = "2001:db8:"

HOST_RE = re.compile(
    r"\b[a-z0-9][a-z0-9-]{0,40}\.(?:local|lan|home\.arpa|ts\.net)\b", re.IGNORECASE
)
ACCOUNT_RE = re.compile(r"\b[a-z0-9._+-]+@([a-z0-9-]+(?:\.[a-z0-9-]+)+)\b", re.IGNORECASE)
ADDRESS_RE = re.compile(r"\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b", re.IGNORECASE)

# The copyright line of LICENSE names the owner on purpose. It is the one line
# that is not compared with the private values.
LICENSE_NAME = "LICENSE"
COPYRIGHT_PREFIX = "Copyright (c) "

PRIVATE_VALUES: list[tuple[re.Pattern[str], str | None]] = []
PNG_FORBIDDEN_CHUNKS = {b"tEXt", b"zTXt", b"iTXt", b"eXIf", b"tIME", b"iCCP"}
SKIPPED_DIRS = {
    ".git", "__pycache__", ".pytest_cache", ".ruff_cache", "venv", "env", "htmlcov",
}  # fmt: skip
# Virtual environments: .venv, and others kept beside it such as .venv-min.
SKIPPED_DIR_PREFIX = ".venv"
SKIPPED_NAMES = {".DS_Store", ".coverage"}

_NUMBER_RE = re.compile(r"[-+]?[0-9]*\.?[0-9]+")


def _name(path: Path) -> str:
    """Return the path relative to the repository for messages."""
    return str(path.relative_to(ROOT))


def _is_skipped(parts: tuple[str, ...]) -> bool:
    """Return whether a path lies in a folder that is not audited."""
    return any(part in SKIPPED_DIRS or part.startswith(SKIPPED_DIR_PREFIX) for part in parts)


def _compact(text: str) -> str:
    """Return text without the spaces, colons and hyphens a value can be broken up by."""
    return re.sub(r"[\s:-]", "", text)


def private_value_pattern(value: str) -> tuple[re.Pattern[str], str | None]:
    """Return how one private value is looked for.

    A number must stand alone: 2.5 is not found in 12.5 or 2.50, and -1.5 is
    not found in the range 0.5-1.5. A word shorter than six characters must
    stand alone as well, with no letter or digit against it, so that a short
    name is found in a path or an identifier but not inside a longer word.
    Anything longer is found wherever it appears, and from eight characters on
    also when it is broken up by spaces, colons or hyphens.
    """
    value = value.strip().lower()
    escaped = re.escape(value)
    if _NUMBER_RE.fullmatch(value):
        return re.compile(r"(?<![0-9.])" + escaped + r"(?!\.?[0-9])"), None
    if len(value) < 6:
        return re.compile(r"(?<![a-z0-9])" + escaped + r"(?![a-z0-9])"), None
    compact = _compact(value)
    return re.compile(escaped), compact if len(compact) >= 8 else None


def load_private_values(path: Path) -> int:
    """Read the private values: one per line; blank lines and # lines are skipped."""
    count = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        value = line.strip()
        if len(value) < 2 or value.startswith("#"):
            continue
        PRIVATE_VALUES.append(private_value_pattern(value))
        count += 1
    return count


def check_jpeg_clean(path: Path) -> list[str]:
    """Return the metadata segments found in a JPEG file."""
    data = path.read_bytes()
    if not data.startswith(b"\xff\xd8"):
        return [f"{_name(path)}: invalid JPEG header"]
    issues = []
    pos = 2
    while pos + 4 <= len(data) and data[pos] == 0xFF:
        marker = data[pos + 1]
        if marker in (0xD9, 0xDA):
            break
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            pos += 2
            continue
        length = struct.unpack(">H", data[pos + 2 : pos + 4])[0]
        payload = data[pos + 4 : pos + 2 + length]
        if marker == 0xE1 and (payload.startswith(b"Exif") or b"ns.adobe.com" in payload):
            issues.append(f"{_name(path)}: contains JPEG APP1 EXIF/XMP metadata")
        elif marker == 0xED:
            issues.append(f"{_name(path)}: contains JPEG APP13 IPTC metadata")
        elif marker == 0xFE:
            issues.append(f"{_name(path)}: contains JPEG COM comment segment")
        pos += 2 + length
    return issues


def check_png_clean(path: Path) -> list[str]:
    """Return the metadata chunks found in a PNG file."""
    data = path.read_bytes()
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return [f"{_name(path)}: invalid PNG header"]
    issues = []
    pos = 8
    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        chunk = data[pos + 4 : pos + 8]
        if chunk in PNG_FORBIDDEN_CHUNKS:
            issues.append(f"{_name(path)}: contains PNG {chunk.decode('ascii')} metadata chunk")
        pos += 12 + length
        if chunk == b"IEND":
            break
    return issues


def _is_documentation_ipv4(match: re.Match[str]) -> bool:
    """Return whether an IPv4 match lies in a range reserved for documentation."""
    return tuple(int(part) for part in match.groups()[:3]) in IPV4_DOCUMENTATION


def _is_ipv6(text: str) -> bool:
    """Return whether a run of hex groups and colons is an IPv6 address.

    A time of day (12:34:56) and a duration (00:00:30) are groups and colons
    too. An address is taken to be a run that has a doubled colon, all eight
    groups, or four groups and more with a letter among them.
    """
    if ADDRESS_RE.fullmatch(text):
        return False  # a hardware address: reported as one
    groups = [group for group in text.split(":") if group]
    if "::" in text:
        return len(groups) >= 2
    return len(groups) == 8 or (len(groups) >= 4 and bool(re.search(r"[a-f]", text, re.I)))


def _check_line(line: str) -> list[str]:
    """Return the generic findings for one line of text."""
    found = [
        f"{label} -> '{match.group(0)}'"
        for label, pattern in TEXT_PATTERNS
        if (match := pattern.search(line))
    ]
    for match in IPV4_RE.finditer(line):
        if all(int(part) <= 255 for part in match.groups()) and not _is_documentation_ipv4(match):
            found.append(f"IPv4 address outside the documentation ranges -> '{match.group(0)}'")
    for match in IPV6_RE.finditer(line):
        text = match.group(1)
        if _is_ipv6(text) and not text.lower().startswith(IPV6_DOCUMENTATION):
            found.append(f"IPv6 address outside the documentation range -> '{text}'")
    found.extend(
        f"Local or private host name -> '{match.group(0)}'"
        for match in HOST_RE.finditer(line)
        if match.group(0).lower() not in ALLOWED_HOSTS
    )
    found.extend(
        f"Account at a host -> '{match.group(0)}'"
        for match in ACCOUNT_RE.finditer(line)
        if not match.group(1).lower().endswith(ALLOWED_MAIL_DOMAINS)
        and match.group(1).lower() not in ALLOWED_HOSTS
    )
    found.extend(
        f"Hardware address -> '{match.group(0)}'"
        for match in ADDRESS_RE.finditer(line)
        if not _is_placeholder(match.group(0).lower().replace("-", ":"))
    )
    return found


def _is_placeholder(address: str) -> bool:
    """Return whether a colon-separated lower-case address is a placeholder."""
    return address in ALLOWED_ADDRESSES or address.startswith(ALLOWED_ADDRESS_PREFIXES)


def _matches_private_value(line: str) -> bool:
    """Return whether a line holds one of the private values."""
    lowered = line.lower()
    compact = None
    for pattern, compact_value in PRIVATE_VALUES:
        if pattern.search(lowered):
            return True
        if compact_value is not None:
            if compact is None:
                compact = _compact(lowered)
            if compact_value in compact:
                return True
    return False


def check_text_file(path: Path, check_generic: bool = True) -> list[str]:
    """Return the findings for a text file."""
    issues = []
    text = path.read_text(encoding="utf-8", errors="replace")
    is_license = path.name == LICENSE_NAME and path.parent == ROOT
    for number, line in enumerate(text.splitlines(), start=1):
        where = f"{_name(path)}:{number}"
        if check_generic:
            issues.extend(f"{where}: {found}" for found in _check_line(line))
        if is_license and line.startswith(COPYRIGHT_PREFIX):
            continue
        if PRIVATE_VALUES and _matches_private_value(line):
            issues.append(f"{where}: matched a private value")
    return issues


def _git_files() -> list[Path] | None:
    """Return the files git tracks or would add, or None outside a work tree."""
    if not (ROOT / ".git").exists():
        return None
    try:
        result = subprocess.run(
            [
                "git",
                "-C",
                str(ROOT),
                "ls-files",
                "-z",
                "--cached",
                "--others",
                "--exclude-standard",
            ],
            capture_output=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    names = [name for name in result.stdout.decode("utf-8").split("\0") if name]
    return [ROOT / name for name in names if (ROOT / name).is_file()]


def files_to_check() -> list[Path]:
    """Return the files the audit reads."""
    files = _git_files()
    if files is None:
        files = [path for path in ROOT.rglob("*") if path.is_file()]
    return sorted(
        path
        for path in files
        if path.name not in SKIPPED_NAMES and not _is_skipped(path.relative_to(ROOT).parts)
    )


def audit() -> tuple[list[str], int]:
    """Check every file in the repository and return the findings."""
    failures: list[str] = []
    checked = 0
    for path in files_to_check():
        checked += 1
        suffix = path.suffix.lower()
        if path.name.lower() in FORBIDDEN_NAMES:
            failures.append(f"{_name(path)}: a file with a user's own settings or password")
        elif suffix in FORBIDDEN_SUFFIXES:
            failures.append(f"{_name(path)}: forbidden file extension '{suffix}'")
        elif suffix in UNSUPPORTED_IMAGE_SUFFIXES:
            failures.append(f"{_name(path)}: use a metadata-free PNG or JPEG, or an SVG")
        elif "secret" in path.name.lower() and path.name != Path(__file__).name:
            failures.append(f"{_name(path)}: file name contains 'secret'")
        elif suffix in (".jpg", ".jpeg"):
            failures.extend(check_jpeg_clean(path))
        elif suffix == ".png":
            failures.extend(check_png_clean(path))
        else:
            is_self = path.resolve() == Path(__file__).resolve()
            failures.extend(check_text_file(path, check_generic=not is_self))
    return failures, checked


def main() -> int:
    """Run the audit from the command line."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument(
        "--private-values",
        default=os.environ.get("AUDIT_PRIVATE_VALUES"),
        help="file kept OUTSIDE the repository, one private value per line",
    )
    args = parser.parse_args()
    count = 0
    if args.private_values:
        values = Path(args.private_values).expanduser().resolve()
        if ROOT == values or ROOT in values.parents:
            print("the private-values file must live outside the repository", file=sys.stderr)
            return 2
        count = load_private_values(values)
    else:
        print(
            "note: no --private-values file given; only generic patterns are checked",
            file=sys.stderr,
        )

    failures, checked = audit()
    if failures:
        print(f"AUDIT FAILED ({len(failures)} issue(s) across {checked} files):", file=sys.stderr)
        for failure in failures:
            print(f"  [FAIL] {failure}", file=sys.stderr)
        return 1
    print(f"AUDIT PASSED: {checked} files, {count} private values checked.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
