"""The room frame of the program, repeated in Python.

This repeats class Room of src/Kinect2Ha.cs (AddZone, SetPolygon, InRoom, Zone
and ToRoom), so that the frame described in the documentation and the made-up
example room can be checked without a sensor. It is a port made by reading the
C#, not the program itself: tests/test_room.py holds a fingerprint of class
Room and fails when the C# changes, so that this file is read against it again.

Python floats are the doubles of the C#. The sensor's own values are 32-bit
floats there (CameraSpacePoint and Vector4); here they are given as doubles,
which makes this port slightly more exact than the program, not different in
kind.
"""

from __future__ import annotations

import math
import re

_NUMBER_RE = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


def _parse(text: str) -> float | None:
    """Read a number as double.TryParse does there, or return None."""
    text = text.strip()
    return float(text) if _NUMBER_RE.fullmatch(text) else None


class Room:
    """The sensor's place in the room, the room's outline and the zones."""

    def __init__(
        self,
        sensor_x: float = 0.0,
        sensor_z: float = 0.0,
        sensor_height: float = 1.50,
        yaw_deg: float = 180.0,
        tilt_deg: float = 0.0,
        x_is_left: bool = True,
    ) -> None:
        self.sx = sensor_x
        self.sz = sensor_z
        self.sh = sensor_height
        self.yaw_deg = yaw_deg
        self.tilt_deg = tilt_deg
        self.x_is_left = x_is_left
        self.poly_x: list[float] | None = None
        self.poly_z: list[float] | None = None
        self._zones: list[tuple[str, list[float]]] = []

    def add_zone(self, name: str, spec: str) -> None:
        """Add a rectangle "x0,x1,z0,z1"; anything else is skipped (AddZone)."""
        parts = spec.split(",")
        if len(parts) != 4:
            return
        numbers = [_parse(part) for part in parts]
        if any(number is None for number in numbers):
            return
        if numbers[0] > numbers[1]:
            numbers[0], numbers[1] = numbers[1], numbers[0]
        if numbers[2] > numbers[3]:
            numbers[2], numbers[3] = numbers[3], numbers[2]
        self._zones.append((name, numbers))

    def set_polygon(self, spec: str) -> None:
        """Set the outline "x,z;x,z;..."; fewer than three points is none (SetPolygon)."""
        xs, zs = [], []
        for point in spec.split(";"):
            pair = point.split(",")
            if len(pair) != 2:
                continue
            x, z = _parse(pair[0]), _parse(pair[1])
            if x is None or z is None:
                continue
            xs.append(x)
            zs.append(z)
        if len(xs) < 3:
            return
        self.poly_x, self.poly_z = xs, zs

    def in_room(self, x: float, z: float) -> bool:
        """Return whether a position is inside the outline; no outline, always (InRoom)."""
        if self.poly_x is None:
            return True
        inside = False
        count = len(self.poly_x)
        j = count - 1
        for i in range(count):
            if (self.poly_z[i] > z) != (self.poly_z[j] > z):
                cross = self.poly_x[i] + (z - self.poly_z[i]) * (
                    self.poly_x[j] - self.poly_x[i]
                ) / (self.poly_z[j] - self.poly_z[i])
                if x < cross:
                    inside = not inside
            j = i
        return inside

    def zone(self, x: float, z: float) -> str:
        """Return the zone of a position: the first rectangle that holds it (Zone)."""
        if not self.in_room(x, z):
            return "other"
        for name, (x0, x1, z0, z1) in self._zones:
            if x0 <= x <= x1 and z0 <= z <= z1:
                return name
        return "mid"

    def floor_normal(self) -> tuple[float, float, float, float]:
        """Return the floor plane ToRoom makes up from the configured tilt and height."""
        tilt = math.radians(self.tilt_deg)
        return (0.0, math.cos(tilt), -math.sin(tilt), self.sh)

    def to_room(
        self,
        point: tuple[float, float, float],
        floor: tuple[float, float, float, float] | None,
    ) -> tuple[float, float, float]:
        """Turn a camera-space point into (x, z, height) in the room (ToRoom).

        floor is the sensor's floor plane (x, y, z, w) when it has one, or None
        for the fallback from the configured tilt and height.
        """
        px, py, pz = point
        if floor is not None:
            length = math.sqrt(floor[0] ** 2 + floor[1] ** 2 + floor[2] ** 2)
            nx, ny, nz = floor[0] / length, floor[1] / length, floor[2] / length
            w = floor[3]
        else:
            nx, ny, nz, w = self.floor_normal()

        height = nx * px + ny * py + nz * pz + w

        # Camera +Z laid onto the floor plane: the level forward direction.
        d = nz
        fx, fy, fz = -d * nx, -d * ny, 1.0 - d * nz
        length = math.sqrt(fx * fx + fy * fy + fz * fz)
        if length < 1e-9:
            return (math.nan, math.nan, height)
        fx, fy, fz = fx / length, fy / length, fz / length

        # normal x forward: the level left direction.
        lx = ny * fz - nz * fy
        ly = nz * fx - nx * fz
        lz = nx * fy - ny * fx

        forward = px * fx + py * fy + pz * fz
        left = px * lx + py * ly + pz * lz
        if not self.x_is_left:
            left = -left

        yaw = math.radians(self.yaw_deg)
        forward_x, forward_z = math.sin(yaw), -math.cos(yaw)
        left_x, left_z = -math.cos(yaw), -math.sin(yaw)

        x = self.sx + forward * forward_x + left * left_x
        z = self.sz + forward * forward_z + left * left_z
        return (x, z, height)
