"""The stand-in for Microsoft.Kinect against the program.

tests/stubs/Microsoft.Kinect.Stub.cs lets the CI check that the program
compiles where the Kinect SDK is not installed. It must declare everything of
Microsoft.Kinect the program names, and nothing more. The list below was made
by reading the program; the parts that can be read off its text by a pattern
are checked that way too. Only a compiler settles it: the Windows job of the
CI.
"""

import re

import pytest

from . import program

STUB = (program.ROOT / "tests" / "stubs" / "Microsoft.Kinect.Stub.cs").read_text(encoding="utf-8")
STUB_CODE = "\n".join(program.strip_comment(line) for line in STUB.splitlines())
CODE = program.without_literals(program.CODE)

# Every type of Microsoft.Kinect the program uses, with the members it uses,
# and where. FrameEdges and BodyFrameReference are not named in the program:
# they are the types of Body.ClippedEdges and of
# BodyFrameArrivedEventArgs.FrameReference.
USED = {
    "KinectSensor": ["GetDefault", "IsAvailableChanged", "Open", "Close", "BodyFrameSource"],
    "BodyFrameSource": ["OpenReader"],
    "BodyFrameReader": ["FrameArrived", "Dispose"],
    "BodyFrameArrivedEventArgs": ["FrameReference"],
    "BodyFrameReference": ["AcquireFrame"],
    "BodyFrame": ["BodyCount", "GetAndRefreshBodyData", "FloorClipPlane", "RelativeTime",
                  "Dispose"],
    "Body": ["IsTracked", "TrackingId", "Joints", "HandLeftState", "HandRightState",
             "HandLeftConfidence", "HandRightConfidence", "ClippedEdges"],
    "Joint": ["Position", "TrackingState"],
    "CameraSpacePoint": ["X", "Y", "Z"],
    "Vector4": ["X", "Y", "Z", "W"],
    "IsAvailableChangedEventArgs": ["IsAvailable"],
    "JointType": [
        "SpineBase", "SpineMid", "Neck", "Head", "ShoulderLeft", "ElbowLeft", "WristLeft",
        "HandLeft", "ShoulderRight", "ElbowRight", "WristRight", "HandRight", "AnkleLeft",
        "FootLeft", "AnkleRight", "FootRight", "SpineShoulder", "HandTipLeft", "ThumbLeft",
        "HandTipRight", "ThumbRight",
    ],
    "TrackingState": ["NotTracked", "Inferred", "Tracked"],
    "HandState": ["NotTracked", "Open", "Closed", "Lasso"],
    "TrackingConfidence": ["High"],
    # The program names no member; the stub has None so that the enum is not empty.
    "FrameEdges": ["None"],
}  # fmt: skip

# The values the SDK documents for the enum members the program names.
ENUM_VALUES = {
    "JointType": {
        "SpineBase": 0, "SpineMid": 1, "Neck": 2, "Head": 3, "ShoulderLeft": 4,
        "ElbowLeft": 5, "WristLeft": 6, "HandLeft": 7, "ShoulderRight": 8, "ElbowRight": 9,
        "WristRight": 10, "HandRight": 11, "AnkleLeft": 14, "FootLeft": 15,
        "AnkleRight": 18, "FootRight": 19, "SpineShoulder": 20, "HandTipLeft": 21,
        "ThumbLeft": 22, "HandTipRight": 23, "ThumbRight": 24,
    },
    "TrackingState": {"NotTracked": 0, "Inferred": 1, "Tracked": 2},
    "HandState": {"NotTracked": 1, "Open": 2, "Closed": 3, "Lasso": 4},
    "TrackingConfidence": {"High": 1},
    "FrameEdges": {"None": 0},
}  # fmt: skip


def _stub_types() -> dict[str, str]:
    """Return type name -> its body in the stub."""
    types = {}
    for match in re.finditer(r"public (?:sealed class|struct|enum) ([A-Za-z0-9]+)", STUB_CODE):
        brace = STUB_CODE.index("{", match.end())
        depth = 0
        for index in range(brace, len(STUB_CODE)):
            if STUB_CODE[index] == "{":
                depth += 1
            elif STUB_CODE[index] == "}":
                depth -= 1
                if depth == 0:
                    types[match.group(1)] = STUB_CODE[brace + 1 : index]
                    break
    return types


TYPES = _stub_types()


def _members(name: str) -> list[str]:
    """Return the members a type of the stub declares."""
    body = TYPES[name]
    if name in ENUM_VALUES:
        return re.findall(r"\b([A-Z][A-Za-z]+) = \d+", body)
    members = re.findall(
        r"public (?:static )?(?:event )?[A-Za-z0-9<>, ]+? ([A-Z][A-Za-z0-9]*)\s*(?:\(|\{|;)", body
    )
    return [member for member in members if member != name or name == "BodyFrameSource"]


def test_the_stub_declares_the_types_the_program_uses_and_no_others() -> None:
    assert set(TYPES) == set(USED)


@pytest.mark.parametrize("name", sorted(USED))
def test_each_type_has_the_members_the_program_uses_and_no_others(name: str) -> None:
    assert sorted(_members(name)) == sorted(USED[name])


@pytest.mark.parametrize("name", sorted(ENUM_VALUES))
def test_enum_values_are_the_sdks(name: str) -> None:
    declared = dict(re.findall(r"\b([A-Z][A-Za-z]+) = (\d+)", TYPES[name]))
    assert {member: int(value) for member, value in declared.items()} == ENUM_VALUES[name]


def test_every_enum_member_in_the_programs_text_is_in_the_list() -> None:
    """Read off the text: JointType.Head, TrackingState.Tracked, KinectSensor.GetDefault."""
    for use in sorted(program.kinect_member_uses()):
        type_name, member = use.split(".")
        assert member in USED[type_name], use
    for name in ("JointType", "TrackingState", "HandState", "TrackingConfidence"):
        in_text = {
            use.split(".")[1] for use in program.kinect_member_uses() if use.startswith(name + ".")
        }
        assert in_text == set(USED[name]), name


def test_every_member_in_the_list_is_in_the_programs_text() -> None:
    for name, members in USED.items():
        if name in ENUM_VALUES:
            continue
        for member in members:
            assert re.search(r"\." + member + r"\b", CODE), name + "." + member


def test_types_the_program_names_are_in_the_stub() -> None:
    """Every name the program uses as a type that is not its own or .NET's."""
    declared_here = set(re.findall(r"\b(?:class|struct|enum) ([A-Za-z0-9]+)", CODE))
    named = set(
        re.findall(r"(?:\(|,\s*|^\s*|private static |static readonly |public |new )"
                   r"([A-Z][A-Za-z0-9]+)(?:\[\])? [a-z_][A-Za-z0-9_]*\s*(?:[=;,)]|$)",
                   CODE, re.MULTILINE)
    )  # fmt: skip
    kinect = {name for name in named if name in USED}
    assert kinect == {
        "KinectSensor", "BodyFrameReader", "Body", "BodyFrame", "BodyFrameArrivedEventArgs",
        "IsAvailableChangedEventArgs", "Joint", "JointType", "HandState", "TrackingState",
        "CameraSpacePoint", "Vector4",
    }  # fmt: skip
    assert not (declared_here & set(USED))


def test_the_program_imports_only_this_namespace_from_outside_dotnet() -> None:
    usings = re.findall(r"^using ([A-Za-z.]+);", program.CODE, re.MULTILINE)
    assert [name for name in usings if not name.startswith("System")] == ["Microsoft.Kinect"]
    assert "namespace Microsoft.Kinect" in STUB_CODE


def test_every_type_is_marked_as_a_stand_in() -> None:
    marks = len(re.findall(r"^\s*// Stand-in for compilation only\.", STUB, re.MULTILINE))
    assert marks == len(USED)
    assert STUB.startswith("// Microsoft.Kinect.Stub.cs - a stand-in for compilation only.")


def test_the_stub_finds_no_sensor() -> None:
    assert "public static KinectSensor GetDefault() { return null; }" in STUB_CODE
