"""The config parser of the program, repeated in Python.

This repeats class Conf of src/Kinect2Ha.cs rule for rule, so that the example
config can be read here the way the program reads it. It is a port made by
reading the C#, not the program itself: tests/test_config.py holds a
fingerprint of class Conf and fails when the C# changes, so that this file is
read against it again.

The rules, with the C# they come from:

* File.ReadAllLines: lines end at CR, LF or CRLF; a byte order mark is dropped.
* line.Trim(), then skip a blank line and one that starts with # or ;.
* IndexOf('='): a line without one, or with it in first place, is skipped.
  The key is the text before the first =, the value everything after it, both
  trimmed. A comment after a value is part of the value.
* Keys are compared without regard to case. A key given twice: the last wins.
* Str: the value, or the default when the key is missing or its value is blank.
* Num: double.TryParse with NumberStyles.Float and the invariant culture; when
  that fails (blank, a trailing comment, a thousands separator) the default.
* Int: Num, then cut towards zero.
* Flag: the default only when the key is missing. Otherwise true for 1, true,
  yes and on in any case, and false for everything else, a blank value too.

Where Python and .NET differ at the edges, this port is the stricter of the
two: Trim() and strip() agree on spaces and tabs but not on every Unicode
space, and a number that overflows a double is not accepted here, as on the
.NET Framework. A number outside the range of int is not handled, as the
C# cast leaves it undefined.
"""

from __future__ import annotations

import math
from pathlib import Path
import re

# NumberStyles.Float: an optional sign, digits with an optional decimal point,
# an optional exponent. The value has been trimmed before it gets here.
_NUMBER_RE = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
# The names the invariant culture gives the values that are not numbers.
_NAMED = {"NaN": math.nan, "Infinity": math.inf, "-Infinity": -math.inf}
_ON = {"1", "true", "yes", "on"}


class Conf:
    """A config file, read as Kinect2Ha.cs reads it."""

    def __init__(self, text: str) -> None:
        self._values: dict[str, str] = {}
        if text.startswith("\ufeff"):
            text = text[1:]
        for raw in re.split(r"\r\n|\r|\n", text):
            line = raw.strip()
            if not line or line.startswith("#") or line.startswith(";"):
                continue
            equals = line.find("=")
            if equals <= 0:
                continue
            self._values[line[:equals].strip().lower()] = line[equals + 1 :].strip()

    @classmethod
    def from_file(cls, path: Path) -> Conf:
        """Read a config file from disk."""
        return cls(Path(path).read_text(encoding="utf-8"))

    def keys(self) -> list[str]:
        """Return the keys that were read, in the order they first appeared."""
        return list(self._values)

    def has(self, key: str) -> bool:
        """Return whether the file sets the key (Conf.Has)."""
        return key.lower() in self._values

    def raw(self, key: str) -> str | None:
        """Return the value as written, or None."""
        return self._values.get(key.lower())

    def str(self, key: str, default: str) -> str:
        """Return a text setting (Conf.Str)."""
        value = self._values.get(key.lower())
        return value if value else default

    def num(self, key: str, default: float) -> float:
        """Return a number (Conf.Num)."""
        value = self._values.get(key.lower())
        if value is None:
            return default
        if value in _NAMED:
            return _NAMED[value]
        if not _NUMBER_RE.fullmatch(value):
            return default
        number = float(value)
        return default if math.isinf(number) else number

    def int(self, key: str, default: int) -> int:
        """Return a whole number (Conf.Int): the number, cut towards zero."""
        return math.trunc(self.num(key, default))

    def flag(self, key: str, default: bool) -> bool:
        """Return an on/off setting (Conf.Flag)."""
        value = self._values.get(key.lower())
        if value is None:
            return default
        return value.strip().lower() in _ON
