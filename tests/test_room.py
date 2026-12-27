"""The room frame, checked on a Python port of the program's own formulas.

room_port.py repeats class Room of src/Kinect2Ha.cs. These tests check what the
documentation says about the frame, and the round trip the program's comments
describe: a point of the room, as the sensor would see it, comes back to itself.
"""

import math

import pytest

from . import program
from .room_port import Room

LEVEL_FLOOR = (0.0, 1.0, 0.0, 1.5)


def test_the_port_was_read_against_this_class() -> None:
    """room_port.py repeats class Room as it was when this fingerprint was taken.

    If this fails, class Room has changed: read room_port.py against it again,
    then put the new fingerprint here.
    """
    assert program.class_fingerprint("Room") == "d694a3667b469e0d"


def test_the_port_starts_from_the_compiled_defaults() -> None:
    defaults = program.config_defaults()
    room = Room()
    assert room.sx == float(defaults["room_sensor_x"][1])
    assert room.sz == float(defaults["room_sensor_z"][1])
    assert room.sh == float(defaults["sensor_height_m"][1])
    assert room.yaw_deg == float(defaults["room_sensor_yaw_deg"][1])
    assert room.tilt_deg == float(defaults["room_sensor_tilt_deg"][1])
    assert room.x_is_left is (defaults["camera_x_left"][1] == "true")


def test_default_frame_z_is_ahead_and_x_is_the_sensors_left() -> None:
    """Sensor at 0,0 and yaw 180: 2 m ahead and 0.5 m to camera +X is x 0.5, z 2.0."""
    x, z, height = Room().to_room((0.5, 0.0, 2.0), LEVEL_FLOOR)
    assert x == pytest.approx(0.5)
    assert z == pytest.approx(2.0)
    assert height == pytest.approx(1.5)


def test_yaw_zero_turns_both_signs() -> None:
    x, z, _ = Room(yaw_deg=0.0).to_room((0.5, 0.0, 2.0), LEVEL_FLOOR)
    assert x == pytest.approx(-0.5)
    assert z == pytest.approx(-2.0)


def test_yaw_ninety_looks_along_x() -> None:
    x, z, _ = Room(yaw_deg=90.0).to_room((0.0, 0.0, 2.0), LEVEL_FLOOR)
    assert x == pytest.approx(2.0)
    assert z == pytest.approx(0.0)


def test_mirrored_sensor() -> None:
    x, z, _ = Room(x_is_left=False).to_room((0.5, 0.0, 2.0), LEVEL_FLOOR)
    assert x == pytest.approx(-0.5)
    assert z == pytest.approx(2.0)


def test_the_sensor_position_is_added() -> None:
    x, z, _ = Room(sensor_x=1.0, sensor_z=-2.0).to_room((0.5, 0.0, 2.0), LEVEL_FLOOR)
    assert x == pytest.approx(1.5)
    assert z == pytest.approx(0.0)


def _camera_point(room: Room, x: float, z: float, height: float, tilt_deg: float):
    """Return where a room point is in the camera space of a sensor tilted down.

    The inverse of ToRoom for a sensor without roll, written out by hand so
    that the round trip does not test the port against itself.
    """
    yaw = math.radians(room.yaw_deg)
    dx, dz = x - room.sx, z - room.sz
    forward = dx * math.sin(yaw) - dz * math.cos(yaw)
    left = -dx * math.cos(yaw) - dz * math.sin(yaw)
    up = height - room.sh
    tilt = math.radians(tilt_deg)
    # Camera axes in the level frame: X is left, Y is up tipped forward by the
    # tilt, Z is forward tipped down by the tilt.
    return (
        left,
        up * math.cos(tilt) + forward * math.sin(tilt),
        forward * math.cos(tilt) - up * math.sin(tilt),
    )


ROOM_POINTS = [
    (-1.2, 1.5, 1.10),
    (-1.0, 1.2, 1.60),
    (1.0, 3.0, 0.60),
    (-1.4, 4.2, 1.70),
    (0.0, 2.5, 1.65),
    (1.8, 0.9, 0.00),
]


@pytest.mark.parametrize("tilt", [0.0, 10.0, 27.0, 45.0])
@pytest.mark.parametrize("point", ROOM_POINTS)
def test_round_trip_with_a_measured_floor(point, tilt: float) -> None:
    """Six points of the room, seen by a tilted sensor that reports its floor plane."""
    room = Room(sensor_height=1.8, tilt_deg=0.0)
    camera = _camera_point(room, *point, tilt_deg=tilt)
    floor = (0.0, math.cos(math.radians(tilt)), -math.sin(math.radians(tilt)), 1.8)
    x, z, height = room.to_room(camera, floor)
    assert (x, z, height) == pytest.approx(point, abs=1e-12)


@pytest.mark.parametrize("tilt", [0.0, 10.0, 27.0, 45.0])
@pytest.mark.parametrize("point", ROOM_POINTS)
def test_round_trip_with_the_configured_tilt(point, tilt: float) -> None:
    """The same points when the sensor reports no floor and the config stands in."""
    room = Room(sensor_height=1.8, tilt_deg=tilt)
    camera = _camera_point(room, *point, tilt_deg=tilt)
    x, z, height = room.to_room(camera, None)
    assert (x, z, height) == pytest.approx(point, abs=1e-12)


def test_round_trip_with_another_yaw_and_position() -> None:
    room = Room(sensor_x=2.0, sensor_z=-1.0, sensor_height=1.4, yaw_deg=300.0)
    for point in ROOM_POINTS:
        camera = _camera_point(room, *point, tilt_deg=20.0)
        floor = (0.0, math.cos(math.radians(20.0)), -math.sin(math.radians(20.0)), 1.4)
        assert room.to_room(camera, floor) == pytest.approx(point, abs=1e-12)


def test_a_floor_point_has_height_zero_under_tilt() -> None:
    room = Room(sensor_height=1.5, tilt_deg=10.0)
    camera = _camera_point(room, 0.0, 2.0, 0.0, tilt_deg=10.0)
    _, z, height = room.to_room(camera, None)
    assert z == pytest.approx(2.0)
    assert height == pytest.approx(0.0, abs=1e-12)


def test_a_floor_plane_need_not_be_unit_length() -> None:
    x, z, height = Room().to_room((0.5, 0.0, 2.0), (0.0, 2.0, 0.0, 1.5))
    assert (x, z, height) == pytest.approx((0.5, 2.0, 1.5))


def test_a_sensor_looking_straight_down_has_no_forward() -> None:
    x, z, _ = Room().to_room((0.5, 0.0, 2.0), (0.0, 0.0, -1.0, 2.0))
    assert math.isnan(x) and math.isnan(z)


# ---------------------------------------------------------------- outline and zones


def test_without_an_outline_everything_is_in_the_room() -> None:
    room = Room()
    assert room.in_room(100.0, -100.0)
    assert room.zone(100.0, -100.0) == "mid"


def test_blank_settings_add_nothing() -> None:
    """The compiled defaults are blank: no outline and no zone."""
    room = Room()
    room.set_polygon("")
    room.add_zone("desk", "")
    assert room.poly_x is None
    assert room.zone(0.0, 1.0) == "mid"


def test_an_outline_needs_three_points() -> None:
    room = Room()
    room.set_polygon("0,0;1,1")
    assert room.poly_x is None
    room.set_polygon("0,0;4,0;bad;4,4;0,4")
    assert room.poly_x == [0.0, 4.0, 4.0, 0.0]


def test_outside_the_outline_is_other_even_inside_a_zone() -> None:
    room = Room()
    room.set_polygon("0,0;4,0;4,4;0,4")
    room.add_zone("desk", "-1,1,-1,1")
    assert room.zone(0.5, 0.5) == "desk"
    assert room.zone(-0.5, 0.5) == "other"


def test_an_l_shaped_outline() -> None:
    room = Room()
    room.set_polygon("0,0;4,0;4,2;2,2;2,4;0,4")
    assert room.in_room(1.0, 3.0)
    assert room.in_room(3.0, 1.0)
    assert not room.in_room(3.0, 3.0)


def test_the_first_zone_wins_where_two_overlap() -> None:
    room = Room()
    room.add_zone("desk", "0,2,0,2")
    room.add_zone("bed", "1,3,1,3")
    assert room.zone(1.5, 1.5) == "desk"
    assert room.zone(2.5, 2.5) == "bed"
    assert room.zone(5.0, 5.0) == "mid"


def test_a_zone_given_backwards_is_turned_round() -> None:
    room = Room()
    room.add_zone("door", "2, 0, 3, 1")
    assert room.zone(1.0, 2.0) == "door"


@pytest.mark.parametrize("spec", ["1,2,3", "1,2,3,4,5", "a,b,c,d", "1;2;3;4"])
def test_a_zone_that_cannot_be_read_is_skipped(spec: str) -> None:
    room = Room()
    room.add_zone("desk", spec)
    assert room.zone(1.5, 3.5) == "mid"


def test_the_edge_of_a_zone_belongs_to_it() -> None:
    room = Room()
    room.add_zone("desk", "0,1,0,1")
    assert room.zone(1.0, 1.0) == "desk"
    assert room.zone(1.0001, 1.0) == "mid"
