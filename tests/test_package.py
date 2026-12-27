"""The example Home Assistant package.

It must be valid YAML, name only entities that exist (the six the program
announces, the two it defines itself, the sun and placeholder lamps), and do
nothing but turn a lamp on.
"""

import json
import re

import yaml

from . import program

PACKAGE_PATH = program.ROOT / "examples" / "home-assistant" / "kinect.yaml"
PACKAGE_TEXT = PACKAGE_PATH.read_text(encoding="utf-8")
PACKAGE = yaml.safe_load(PACKAGE_TEXT)

DECLARED = set(program.declared_entities())
# Entities every Home Assistant has, and lamps for the reader to replace.
BUILT_IN = {"sun.sun"}
PLACEHOLDER_PREFIX = "light.example_"

_ENTITY_DOMAINS = (
    "sensor", "binary_sensor", "event", "light", "switch", "sun", "climate", "cover",
    "fan", "lock", "media_player", "input_boolean", "input_number", "input_select",
    "input_datetime", "script", "scene", "person", "device_tracker", "alarm_control_panel",
    "humidifier", "water_heater", "valve", "siren", "vacuum", "notify", "button", "number",
    "select",
)  # fmt: skip
_ENTITY_RE = re.compile(r"\b(" + "|".join(_ENTITY_DOMAINS) + r")\.([a-z0-9_]+)\b")


def _defined_by_the_package() -> set[str]:
    """Return the ids of the template entities the package defines, from their names."""
    defined = set()
    for block in PACKAGE["template"]:
        for domain, entities in block.items():
            for entity in entities:
                defined.add(domain + "." + program.slugify(entity["name"]))
    return defined


def _walk(node, key=None):
    """Yield (key, value) for every scalar in the package."""
    if isinstance(node, dict):
        for name, value in node.items():
            yield from _walk(value, name)
    elif isinstance(node, list):
        for value in node:
            yield from _walk(value, key)
    else:
        yield key, node


def _actions() -> list[str]:
    return [value for key, value in _walk(PACKAGE) if key in ("action", "service")]


def _named_entities() -> set[str]:
    """Return every entity id in the package: in entity_id keys and inside templates."""
    named = set()
    actions = set(_actions())
    for key, value in _walk(PACKAGE):
        if not isinstance(value, str) or key in ("action", "service", "id", "unique_id"):
            continue
        for match in _ENTITY_RE.finditer(value):
            if match.group(0) not in actions:
                named.add(match.group(0))
    return named


def test_it_is_yaml_with_two_parts() -> None:
    assert set(PACKAGE) == {"template", "automation"}


def test_it_defines_two_sensors() -> None:
    assert _defined_by_the_package() == {
        "binary_sensor.kinect_seated_at_desk",
        "binary_sensor.kinect_someone_at_door",
    }


def test_it_names_only_entities_that_exist() -> None:
    allowed = DECLARED | _defined_by_the_package() | BUILT_IN
    named = _named_entities()
    unknown = {entity for entity in named - allowed if not entity.startswith(PLACEHOLDER_PREFIX)}
    assert unknown == set()
    # And it does use the program's entities.
    assert named & DECLARED == {
        "sensor.kinect_bodies",
        "binary_sensor.kinect_floor_plane_locked",
    }


def test_the_header_lists_the_programs_entities() -> None:
    """The comment at the top names all six, with the ids Home Assistant forms."""
    header = PACKAGE_TEXT.split("\ntemplate:")[0]
    for entity in DECLARED:
        assert entity in header, entity
    in_header = {match.group(0) for match in _ENTITY_RE.finditer(header)}
    extra = {
        entity
        for entity in in_header - DECLARED
        if not entity.startswith(PLACEHOLDER_PREFIX) and entity != "sensor.study_kinect_bodies"
    }
    assert extra == set()


def test_it_only_turns_lamps_on() -> None:
    assert _actions() == ["light.turn_on", "light.turn_on"]
    for word in ("turn_off", "toggle", "climate", "cover", "lock", "fan", "switch"):
        assert not re.search(r"\b" + word + r"\b", yaml.safe_dump(PACKAGE)), word


def test_the_lamps_are_placeholders() -> None:
    targets = []
    for rule in PACKAGE["automation"]:
        for action in rule["actions"]:
            targets.append(action["target"]["entity_id"])
    assert targets == ["light.example_desk_lamp", "light.example_door_lamp"]


def test_the_rules_start_from_off_not_from_unavailable() -> None:
    for rule in PACKAGE["automation"]:
        for trigger in rule["triggers"]:
            assert trigger["from"] == "off" and trigger["to"] == "on"
            assert trigger["entity_id"] in _defined_by_the_package()


def test_the_sensors_go_unavailable_with_the_program() -> None:
    for block in PACKAGE["template"]:
        for entities in block.values():
            for entity in entities:
                assert entity["availability"] == "{{ has_value('sensor.kinect_bodies') }}"
                assert entity["unique_id"].startswith("kinect2ha_example_")


def test_the_templates_read_what_the_state_message_has() -> None:
    state = json.loads(program.state_document())
    attributes = set(
        re.findall(r"state_attr\('sensor\.kinect_bodies', '([a-z_]+)'\)", PACKAGE_TEXT)
    )
    assert attributes == {"bodies_detail", "zones"}
    assert attributes <= set(state)
    detail = state["bodies_detail"][0]
    for key, value in re.findall(r"selectattr\('([a-z_]+)', 'eq', '([a-z]+)'\)", PACKAGE_TEXT):
        assert key in detail, key
        assert value in ("desk", "seated")
    assert "door" in state["zones"] and ".get('door', 0)" in PACKAGE_TEXT


def test_the_zone_and_posture_words_are_the_programs() -> None:
    assert '"desk"' in program.CODE and '"door"' in program.CODE
    assert '"seated"' in program.CODE
