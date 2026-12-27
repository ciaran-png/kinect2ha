"""The example config, read the way the program reads it.

conf_port.py repeats the program's own parser (class Conf of src/Kinect2Ha.cs)
in Python. These tests read kinect2ha.conf.example through that port and
compare it with the keys and defaults in the C# text.
"""

import math
import re

import pytest

from . import program
from .conf_port import Conf
from .room_port import Room

EXAMPLE_PATH = program.ROOT / "kinect2ha.conf.example"
EXAMPLE_TEXT = EXAMPLE_PATH.read_text(encoding="utf-8")
EXAMPLE = Conf(EXAMPLE_TEXT)
READS = program.config_reads()
DEFAULTS = program.config_defaults()

# Settings that are shown in the example as a commented-out line: they are off
# or left to a default that depends on the computer.
COMMENTED_OUT = {
    "host_name",
    "log_dir",
    "heartbeat_file",
    "joints_udp_host",
    "joints_udp_port",
    "joints_udp_every",
}
# The four lines of the made-up example room, commented out as well.
EXAMPLE_ROOM_KEYS = {"room_poly", "zone_desk", "zone_bed", "zone_door"}

_SAMPLE_RE = re.compile(r"^#\s{3}([a-z0-9_]+)\s*=\s*(.*)$", re.MULTILINE)


def _samples() -> list[tuple[str, str]]:
    """Return the commented-out sample settings: lines that start with '#   key ='."""
    return [(key, value.strip()) for key, value in _SAMPLE_RE.findall(EXAMPLE_TEXT)]


def test_the_port_was_read_against_this_parser() -> None:
    """conf_port.py repeats class Conf as it was when this fingerprint was taken.

    If this fails, class Conf has changed: read conf_port.py against it again,
    then put the new fingerprint here.
    """
    assert program.class_fingerprint("Conf") == "2e9a5afe9e54a0f2"


def test_the_program_reads_sixty_four_keys() -> None:
    assert len(READS) == 64


def test_a_key_read_twice_has_one_default() -> None:
    for key, places in READS.items():
        assert len(set(places)) == 1, key


def test_every_key_in_the_example_is_one_the_program_reads() -> None:
    unknown = [key for key in EXAMPLE.keys() if key not in READS]
    assert unknown == []


def test_every_key_the_program_reads_is_in_the_example() -> None:
    shown = set(EXAMPLE.keys()) | {key for key, _ in _samples()}
    assert sorted(set(READS) - shown) == []


def test_commented_out_samples_are_keys_the_program_reads() -> None:
    samples = {key for key, _ in _samples()}
    assert samples <= set(READS)
    assert samples == COMMENTED_OUT | EXAMPLE_ROOM_KEYS


def test_no_key_is_set_twice() -> None:
    active = [
        line.split("=", 1)[0].strip().lower()
        for line in EXAMPLE_TEXT.splitlines()
        if line.strip() and line.strip()[0] not in "#;" and "=" in line
    ]
    assert len(active) == len(set(active))


def test_it_starts_dry() -> None:
    """run.cmd copies the example on its first run, so the example must publish nothing."""
    assert EXAMPLE.raw("dry_run") == "true"
    assert EXAMPLE.flag("dry_run", False) is True


@pytest.mark.parametrize("key", sorted(k for k, v in DEFAULTS.items() if v[0] in ("Num", "Int")))
def test_every_number_is_read_as_a_number(key: str) -> None:
    """A number the parser cannot read falls back to the default without a word."""
    if key in COMMENTED_OUT:
        value = dict(_samples())[key]
        conf = Conf(key + " = " + value)
    else:
        conf = EXAMPLE
    assert conf.has(key)
    first, second = conf.num(key, -12345.0), conf.num(key, 54321.0)
    assert first == second, key + " is not read as a number: " + repr(conf.raw(key))


@pytest.mark.parametrize("key", sorted(k for k, v in DEFAULTS.items() if v[0] == "Flag"))
def test_every_switch_is_plainly_on_or_off(key: str) -> None:
    assert EXAMPLE.raw(key) in ("true", "false")


@pytest.mark.parametrize("key", sorted(DEFAULTS))
def test_the_example_states_the_compiled_default(key: str) -> None:
    """Every setting in the example is the default the program has without it."""
    kind, default = DEFAULTS[key]
    if key in COMMENTED_OUT:
        assert not EXAMPLE.has(key)
        return
    if kind == "Str":
        assert default not in program.RUNTIME_DEFAULTS, key
        assert EXAMPLE.str(key, "<missing>") in (default, "<missing>") or (
            EXAMPLE.raw(key) == "" and default == ""
        )
        assert (EXAMPLE.raw(key) or "") == default
    elif kind == "Flag":
        assert EXAMPLE.flag(key, default != "true") is (default == "true")
    else:
        assert EXAMPLE.num(key, math.nan) == float(default)
        if kind == "Int":
            assert EXAMPLE.int(key, -1) == int(default)


def test_runtime_defaults_are_the_three_commented_out() -> None:
    runtime = {k for k, v in DEFAULTS.items() if v[1] in program.RUNTIME_DEFAULTS}
    assert runtime == {"host_name", "log_dir", "heartbeat_file"}
    assert runtime <= COMMENTED_OUT


def test_the_joint_stream_is_off() -> None:
    assert not EXAMPLE.has("joints_udp_host")
    assert DEFAULTS["joints_udp_host"] == ("Str", "")


def test_the_room_defaults_are_neutral() -> None:
    """Blank values fall back to the compiled defaults, so those must be nobody's room."""
    assert DEFAULTS["room_poly"] == ("Str", "")
    for zone in ("zone_desk", "zone_bed", "zone_door"):
        assert DEFAULTS[zone] == ("Str", "")
        assert EXAMPLE.raw(zone) == ""
    assert float(DEFAULTS["room_sensor_x"][1]) == 0.0
    assert float(DEFAULTS["room_sensor_z"][1]) == 0.0
    assert float(DEFAULTS["room_sensor_yaw_deg"][1]) == 180.0
    assert float(DEFAULTS["room_sensor_tilt_deg"][1]) == 0.0


def test_no_default_is_an_address() -> None:
    for key, (_, default) in DEFAULTS.items():
        assert not re.search(r"\d+\.\d+\.\d+\.\d+", default), key


def _example_room() -> Room:
    """Return the made-up room of the commented-out sample lines."""
    samples = dict(_samples())
    conf = Conf("\n".join(key + " = " + samples[key] for key in sorted(EXAMPLE_ROOM_KEYS)))
    room = Room(
        sensor_x=EXAMPLE.num("room_sensor_x", math.nan),
        sensor_z=EXAMPLE.num("room_sensor_z", math.nan),
        sensor_height=EXAMPLE.num("sensor_height_m", math.nan),
        yaw_deg=EXAMPLE.num("room_sensor_yaw_deg", math.nan),
        tilt_deg=EXAMPLE.num("room_sensor_tilt_deg", math.nan),
        x_is_left=EXAMPLE.flag("camera_x_left", False),
    )
    room.set_polygon(conf.str("room_poly", ""))
    # The order the program adds them in: first match wins.
    room.add_zone("desk", conf.str("zone_desk", ""))
    room.add_zone("bed", conf.str("zone_bed", ""))
    room.add_zone("door", conf.str("zone_door", ""))
    return room


@pytest.mark.parametrize(
    ("x", "z", "zone"),
    [
        (-1.2, 1.5, "desk"),
        (1.0, 3.0, "bed"),
        (-1.4, 4.2, "door"),
        (0.0, 2.0, "mid"),
        (1.5, 1.0, "mid"),
        (3.0, 1.0, "other"),
        (0.0, 5.0, "other"),
    ],
)
def test_the_example_room_reads_as_described(x: float, z: float, zone: str) -> None:
    room = _example_room()
    assert room.poly_x is not None and len(room.poly_x) == 4
    assert room.zone(x, z) == zone


def test_the_example_room_is_what_is_in_front_of_the_sensor() -> None:
    """With the default frame, a person 2 m in front and 1.2 m to the sensor's right."""
    room = _example_room()
    x, z, height = room.to_room((-1.2, -0.4, 2.0), (0.0, 1.0, 0.0, 1.5))
    assert (round(x, 6), round(z, 6), round(height, 6)) == (-1.2, 2.0, 1.1)
    assert room.zone(x, z) == "desk"


# ---------------------------------------------------------------- the parser's own rules


def test_a_comment_after_a_value_is_part_of_the_value() -> None:
    conf = Conf("heartbeat_s = 10  # seconds\nmqtt_host = broker # mine")
    assert conf.int("heartbeat_s", 99) == 99
    assert conf.str("mqtt_host", "x") == "broker # mine"


def test_a_blank_value_is_the_default_except_for_a_switch() -> None:
    conf = Conf("zone_bed =\nsensor_height_m =\ndry_run =\n")
    assert conf.str("zone_bed", "fallback") == "fallback"
    assert conf.num("sensor_height_m", 1.5) == 1.5
    assert conf.flag("dry_run", True) is False
    assert Conf("").flag("dry_run", True) is True


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("1", True),
        ("true", True),
        ("YES", True),
        ("On", True),
        ("0", False),
        ("no", False),
        ("maybe", False),
    ],
)
def test_switch_words(text: str, value: bool) -> None:
    assert Conf("k = " + text).flag("k", not value) is value


def test_lines_that_are_skipped() -> None:
    conf = Conf("# a = 1\n; b = 2\n\n   \nno equals sign\n= 5\n  c = 3  \n")
    assert conf.keys() == ["c"]
    assert conf.int("c", 0) == 3


def test_keys_ignore_case_and_the_last_one_wins() -> None:
    conf = Conf("Dry_Run = true\ndry_run = false\nmqtt_base = a=b\r\nha_area = x\rhost_name = y")
    assert conf.flag("DRY_RUN", True) is False
    assert conf.str("mqtt_base", "") == "a=b"
    assert conf.str("ha_area", "") == "x"
    assert conf.str("host_name", "") == "y"


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("42", 42.0),
        ("-0.5", -0.5),
        ("+1", 1.0),
        (".5", 0.5),
        ("5.", 5.0),
        ("1e3", 1000.0),
        ("2.5E-1", 0.25),
    ],
)
def test_numbers_that_are_read(text: str, value: float) -> None:
    assert Conf("k = " + text).num("k", 7.0) == value


@pytest.mark.parametrize("text", ["", "1,000", "0x10", "1_000", "ten", "1.2.3", "1 2", "1e400"])
def test_numbers_that_are_not_read(text: str) -> None:
    assert Conf("k = " + text).num("k", 7.0) == 7.0


def test_a_whole_number_is_cut_not_rounded() -> None:
    assert Conf("k = 2.9").int("k", 0) == 2
    assert Conf("k = -2.9").int("k", 0) == -2


def test_a_byte_order_mark_is_dropped() -> None:
    assert Conf("\ufeffdry_run = false").flag("dry_run", True) is False
