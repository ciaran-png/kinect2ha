"""Read facts out of src/Kinect2Ha.cs without compiling it.

The program is C# and is built on Windows. These helpers read its text, so the
Python tests can check the files around it against what the program itself
says: which config keys it reads and with which defaults, which entities it
announces to Home Assistant, and its version.

Nothing here runs the program. Where a rule of the program is repeated in
Python (the config parser in conf.py, the room frame in room.py), the module
says which lines of the source it repeats.
"""

from __future__ import annotations

import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent.parent
SOURCE_PATH = ROOT / "src" / "Kinect2Ha.cs"
SOURCE = SOURCE_PATH.read_text(encoding="utf-8")

# C.Str("key", "default"), C.Num("key", 0.25), C.Int("key", 500), C.Flag("key", true).
# The default runs to the closing parenthesis of the call; none of the
# defaults in the file contains a parenthesis of its own except the three
# that are not literals (the computer's name and two paths beside the program).
_READ_RE = re.compile(
    r'C\.(Str|Num|Int|Flag)\("([a-z0-9_]+)",\s*'
    r'("(?:[^"\\]|\\.)*"|[-0-9.]+|true|false|[A-Za-z.]+(?:\([^()]*\))?)\)'
)

# The defaults that are worked out when the program starts.
RUNTIME_DEFAULTS = {
    "Environment.MachineName": "the computer's name",
    'Path.Combine(dir, "events")': "the folder events beside the program",
    'Path.Combine(dir, "kinect2ha.heartbeat")': "kinect2ha.heartbeat beside the program",
}


def strip_comment(line: str) -> str:
    """Return a line of C# without its // comment, leaving string literals alone."""
    in_string = False
    in_char = False
    index = 0
    while index < len(line):
        char = line[index]
        if in_string or in_char:
            if char == "\\":
                index += 2
                continue
            if in_string and char == '"':
                in_string = False
            elif in_char and char == "'":
                in_char = False
        elif char == '"':
            in_string = True
        elif char == "'":
            in_char = True
        elif line.startswith("//", index):
            return line[:index]
        index += 1
    return line


CODE = "\n".join(strip_comment(line) for line in SOURCE.splitlines())


def unquote(literal: str) -> str:
    """Return the text of a C# string literal such as "a\\"b"."""
    assert literal.startswith('"') and literal.endswith('"'), literal
    body = literal[1:-1]
    out = []
    index = 0
    while index < len(body):
        char = body[index]
        if char == "\\":
            index += 1
            out.append({"n": "\n", "r": "\r", "t": "\t"}.get(body[index], body[index]))
        else:
            out.append(char)
        index += 1
    return "".join(out)


def config_reads() -> dict[str, list[tuple[str, str]]]:
    """Return every config key the program reads: key -> [(kind, default), ...].

    A key read in two places appears twice, so a test can require that both
    places agree on the default.
    """
    reads: dict[str, list[tuple[str, str]]] = {}
    for kind, key, default in _READ_RE.findall(CODE):
        reads.setdefault(key, []).append((kind, default))
    return reads


def config_defaults() -> dict[str, tuple[str, str]]:
    """Return key -> (kind, default as the program would hold it, as text)."""
    defaults: dict[str, tuple[str, str]] = {}
    for key, places in config_reads().items():
        kind, default = places[0]
        if default.startswith('"'):
            default = unquote(default)
        defaults[key] = (kind, default)
    return defaults


def version() -> str:
    """Return the version the program reports to Home Assistant as sw_version."""
    match = re.search(r'\\"sw\\":\\"kinect2ha ([0-9]+\.[0-9]+\.[0-9]+)\\"', CODE)
    assert match, "the sw_version string was not found in BuildDiscovery"
    return match.group(1)


# ---------------------------------------------------------------- discovery


def _method_body(name: str) -> str:
    """Return the text of a method of the program, braces included."""
    start = CODE.index("private static void " + name + "(")
    brace = CODE.index("{", start)
    depth = 0
    for index in range(brace, len(CODE)):
        if CODE[index] == "{":
            depth += 1
        elif CODE[index] == "}":
            depth -= 1
            if depth == 0:
                return CODE[brace : index + 1]
    raise AssertionError("unbalanced braces in " + name)


_TOKEN_RE = re.compile(
    r'\s*("(?:[^"\\]|\\.)*"'  # a string literal
    r'|Esc\(C\.Str\("[a-z_]+",\s*"(?:[^"\\]|\\.)*"\)\)'  # Esc(C.Str("key", "default"))
    r"|[A-Za-z_][A-Za-z0-9_]*"  # a variable
    r"|\+)"
)


def _evaluate(expression: str, names: dict[str, str], conf: dict[str, str]) -> str:
    """Work out a C# expression that only joins strings with +."""
    out = []
    position = 0
    expression = expression.strip()
    expect_value = True
    while position < len(expression):
        match = _TOKEN_RE.match(expression, position)
        assert match, "cannot read: " + expression[position : position + 40]
        token = match.group(1)
        position = match.end()
        if token == "+":
            assert not expect_value, expression
            expect_value = True
            continue
        assert expect_value, expression
        expect_value = False
        if token.startswith('"'):
            out.append(unquote(token))
        elif token.startswith("Esc("):
            key, default = re.match(
                r'Esc\(C\.Str\("([a-z_]+)",\s*("(?:[^"\\]|\\.)*")\)\)', token
            ).groups()
            value = conf.get(key) or unquote(default)
            # Esc() of the program: quotes and backslashes get a backslash.
            out.append(value.replace("\\", "\\\\").replace('"', '\\"'))
        else:
            out.append(names[token])
    assert not expect_value, expression
    return "".join(out)


def _conf_str(conf: dict[str, str], key: str) -> str:
    """Return a text setting as the program's Conf.Str would."""
    kind, default = config_defaults()[key]
    assert kind == "Str", key
    return conf.get(key) or default


def discovery(conf: dict[str, str] | None = None) -> list[dict]:
    """Return the discovery messages BuildDiscovery would queue.

    Each entry has topic, component, object and payload (the JSON text as the
    program would send it). conf holds settings that differ from the compiled
    defaults; only text settings matter here.
    """
    conf = dict(conf or {})
    base = _conf_str(conf, "mqtt_base").rstrip("/")
    names = {
        "_availTopic": base + "/availability",
        "_stateTopic": base + "/state",
        "_gestureTopic": base + "/gesture",
    }
    prefix = _conf_str(conf, "mqtt_discovery_prefix").rstrip("/")
    node = _conf_str(conf, "mqtt_node_id")

    body = _method_body("BuildDiscovery")
    statements = [part.strip() for part in body.strip("{}").split(";")]
    messages = []
    for statement in statements:
        statement = " ".join(statement.split())
        if not statement:
            continue
        assign = re.match(r"string (dev|avail) = (.+)$", statement)
        if assign:
            names[assign.group(1)] = _evaluate(assign.group(2), names, conf)
            continue
        if statement.startswith("string prefix =") or statement.startswith("string node ="):
            continue
        add = re.match(r'Add\(mq, prefix, "([a-z_]+)", node, "([a-z_]+)", (.+)\)$', statement)
        assert add, "a statement of BuildDiscovery this reader does not know: " + statement
        component, obj, expression = add.groups()
        messages.append(
            {
                "component": component,
                "object": obj,
                "topic": "/".join((prefix, component, node, obj, "config")),
                "payload": _evaluate(expression, names, conf),
            }
        )
    return messages


def slugify(text: str) -> str:
    """Lower-case a name and join its words with underscores, as an entity id is."""
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def declared_entities(conf: dict[str, str] | None = None) -> dict[str, dict]:
    """Return entity id -> discovery payload for the entities the program declares.

    The program does not choose entity ids. Home Assistant forms them from the
    device name and the entity name ("Kinect" and "Bodies in room" give
    sensor.kinect_bodies_in_room). That holds when the device has no area and
    no other entity has the id already; see docs/how-it-works.md.
    """
    entities = {}
    for message in discovery(conf):
        payload = json.loads(message["payload"])
        object_id = slugify(payload["dev"]["name"] + " " + payload["name"])
        entities[message["component"] + "." + object_id] = payload
    return entities


# ---------------------------------------------------------------- Kinect API use


def kinect_member_uses() -> set[str]:
    """Return the Type.Member names of Microsoft.Kinect that the program's text names.

    Only the names that can be read off the text: enum members and static
    calls. Members reached through a variable are listed by hand in
    tests/test_stub.py, next to the lines that use them.
    """
    uses = set()
    for enum in ("JointType", "TrackingState", "HandState", "TrackingConfidence"):
        for member in re.findall(r"\b" + enum + r"\.([A-Z][A-Za-z]+)\b", CODE):
            uses.add(enum + "." + member)
    for member in re.findall(r"\bKinectSensor\.([A-Z][A-Za-z]+)\b", CODE):
        uses.add("KinectSensor." + member)
    return uses


# ---------------------------------------------------------------- published documents


def _method(name: str) -> str:
    """Return the body of a method of Program by name, whatever it returns."""
    match = re.search(r"private static [A-Za-z0-9_<>\[\]]+ " + name + r"\(", CODE)
    assert match, name + " not found"
    brace = CODE.index("{", match.start())
    depth = 0
    for index in range(brace, len(CODE)):
        if CODE[index] == "{":
            depth += 1
        elif CODE[index] == "}":
            depth -= 1
            if depth == 0:
                return CODE[brace : index + 1]
    raise AssertionError("unbalanced braces in " + name)


_LITERAL_RE = re.compile(r'\s*("(?:[^"\\]|\\.)*")\s*(\+?)')


def _format_string(body: str, marker: str) -> str:
    """Return the format string that follows a marker: its literals, joined."""
    position = body.index(marker) + len(marker)
    parts = []
    while True:
        match = _LITERAL_RE.match(body, position)
        if not match:
            break
        parts.append(unquote(match.group(1)))
        position = match.end()
        if not match.group(2):
            break
    assert parts, "no format string after " + marker
    return "".join(parts)


def csharp_format(template: str, *args: object) -> str:
    """Fill a C# composite format string: {0}, {3:F2}, and {{ }} for braces."""
    return re.sub(r"\{(\d+):F(\d)\}", r"{\1:.\2f}", template).format(*args)


_FORMAT_CALL = "string.Format(CultureInfo.InvariantCulture,"


def body_detail(
    slot: str = "b1",
    posture: str = "seated",
    zone: str = "desk",
    head_m: float = 1.10,
    x: float = -1.20,
    z: float = 1.50,
    range_m: float = 2.40,
    hand: str = "none",
) -> str:
    """Return one entry of bodies_detail as OnBodyFrame writes it."""
    template = _format_string(_method("OnBodyFrame"), "postures.Add(" + _FORMAT_CALL)
    return csharp_format(template, slot, posture, zone, head_m, x, z, range_m, hand)


def state_document(bodies: list[str] | None = None) -> str:
    """Return a state message as PostState writes it, with made-up values."""
    bodies = [body_detail()] if bodies is None else bodies
    template = _format_string(_method("PostState"), "string json = " + _FORMAT_CALL)
    zones = {"desk": 0, "bed": 0, "door": 0, "mid": 0, "other": 0}
    for body in bodies:
        zones[json.loads(body)["zone"]] += 1
    in_room = len(bodies) - zones["other"]
    return csharp_format(
        template,
        len(bodies),  # 0 bodies
        in_room,  # 1 in_room
        "none",  # 2 engaged
        ",".join(bodies),  # 3 bodies_detail
        zones["desk"],
        zones["bed"],
        zones["door"],
        zones["mid"],
        zones["other"],
        "false",  # 9 hand_raised
        "none",  # 10 hand
        30.0,  # 11 fps
        "true",  # 12 floor_ok
        10.0,  # 13 tilt_deg
        1.50,  # 14 sensor_h_m
        "measured",  # 15 height_source
        1.50,  # 16 est_h_m
        "heartbeat",  # 17 reason
        "true",  # 18 link_ok
        60,  # 19 uptime_s
        7,  # 20 seq
        "2026-01-01T12:00:00.000-05:00",  # 21 ts
        "kinect-pc",  # 22 host
        0,  # 23 phantoms
    )


def gesture_document(raised: bool = True) -> str:
    """Return a gesture message as FireGesture writes it, with made-up values.

    A hand raise carries the parts of its confidence; a swipe does not.
    """
    body = _method("FireGesture")
    template = _format_string(body, "string json = " + _FORMAT_CALL)
    split = ""
    if raised:
        split_template = _format_string(body, 'string split = hs == null ? "" : ' + _FORMAT_CALL)
        split = csharp_format(split_template, 0.71, 0.95, 0.24, 0.04, 0.71)
    return csharp_format(
        template,
        "hand_raised" if raised else "swipe_left",  # 0 event_type and gesture
        "b1",  # 1 body
        "right",  # 2 hand
        0.79 if raised else 0.72,  # 3 confidence
        520 if raised else 400,  # 4 duration_ms
        0.38 if raised else 0.45,  # 5 travel_m
        "standing",  # 6 posture
        "mid",  # 7 zone
        0.10,  # 8 x
        2.60,  # 9 z
        "false" if raised else "true",  # 10 engaged: the raise itself opens the window
        8,  # 11 seq
        "2026-01-01T12:00:05.000-05:00",  # 12 ts
        "kinect-pc",  # 13 host
        split,  # 14 the parts of a raise's confidence
    )


def gesture_names() -> list[str]:
    """Return the gestures the program can publish, from its calls to FireGesture."""
    names = re.findall(r'FireGesture\(st, "([a-z_]+)"', CODE)
    names += re.findall(r'"(swipe_(?:left|right|up|down))"', _method("TrySwipe"))
    return sorted(set(names))


# ---------------------------------------------------------------- fingerprints


def class_fingerprint(name: str) -> str:
    """Return a short fingerprint of a class of the program.

    Comments and spacing do not count. The ports in conf_port.py and
    room_port.py were made by reading a class; a test holds the fingerprint of
    what was read and fails when the code of the class changes.
    """
    import hashlib

    start = CODE.index("internal class " + name + "\n")
    brace = CODE.index("{", start)
    depth = 0
    for index in range(brace, len(CODE)):
        if CODE[index] == "{":
            depth += 1
        elif CODE[index] == "}":
            depth -= 1
            if depth == 0:
                text = " ".join(CODE[start : index + 1].split())
                return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    raise AssertionError("unbalanced braces in class " + name)


def without_literals(code: str) -> str:
    """Return C# code with the text of its string and character literals removed.

    For checks on the code itself (braces, operators), which a quote or a
    brace inside a literal would upset. Give it code without comments.
    """
    out = []
    index = 0
    quote = ""
    while index < len(code):
        char = code[index]
        if quote:
            if char == "\\":
                index += 2
                continue
            if char == quote:
                out.append(char)
                quote = ""
        elif char in "\"'":
            quote = char
            out.append(char)
        else:
            out.append(char)
        index += 1
    return "".join(out)
