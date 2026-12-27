"""The self-test stays a copy of the program's own code."""

import re
import subprocess
import sys

from . import program

ROOT = program.ROOT
PROBE = (ROOT / "selftest" / "TravelProbe.cs").read_text(encoding="utf-8")


def test_the_probe_on_disk_is_what_the_generator_writes() -> None:
    """gen_probe.py copies two functions out of the source; the file must be current."""
    result = subprocess.run(
        [sys.executable, "-B", str(ROOT / "selftest" / "gen_probe.py"), "--check"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def _function(text: str, signature: str) -> str:
    start = text.index(signature)
    brace = text.index("{", start)
    depth = 0
    for index in range(brace, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return " ".join(text[start : index + 1].split())
    raise AssertionError(signature)


def test_the_probe_holds_the_programs_functions() -> None:
    for signature in (
        "internal class Sample",
        "internal static void PushHeight",
        "internal static double RiseOver",
    ):
        assert _function(PROBE, signature) == _function(program.SOURCE, signature)


def test_the_probe_uses_the_programs_defaults() -> None:
    defaults = program.config_defaults()
    window = re.search(r"const int WIN = (\d+);", PROBE).group(1)
    need = re.search(r"const double NEED = ([0-9.]+);", PROBE).group(1)
    assert int(window) == int(defaults["hand_raise_travel_window_ms"][1])
    assert float(need) == float(defaults["hand_raise_min_travel_m"][1])


def test_the_probe_has_nine_cases() -> None:
    assert len(re.findall(r"^\s+Check\(", PROBE, re.MULTILINE)) == 9
