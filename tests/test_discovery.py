"""What the program announces to Home Assistant, read off its source.

program.discovery() works out the strings BuildDiscovery joins together. The
program is not run; these tests check that the result is what Home Assistant's
MQTT discovery expects, and that the messages the program writes are JSON.
"""

import json
import re

import pytest

from . import program

MESSAGES = program.discovery()
PAYLOADS = {message["object"]: json.loads(message["payload"]) for message in MESSAGES}

# The abbreviated keys of Home Assistant's MQTT discovery that the program uses.
KNOWN_KEYS = {
    "name", "uniq_id", "stat_t", "val_tpl", "json_attr_t", "stat_cla", "ic",
    "avty_t", "pl_avail", "pl_not_avail", "dev", "ent_cat", "unit_of_meas", "evt_typ",
}  # fmt: skip
KNOWN_DEVICE_KEYS = {"ids", "name", "mf", "mdl", "sw", "sa"}


def test_six_entities_on_three_platforms() -> None:
    assert [(m["component"], m["object"]) for m in MESSAGES] == [
        ("sensor", "bodies"),
        ("sensor", "in_room"),
        ("binary_sensor", "hand_raised"),
        ("binary_sensor", "floor_locked"),
        ("sensor", "fps"),
        ("event", "gesture"),
    ]


def test_every_payload_is_json() -> None:
    for message in MESSAGES:
        assert isinstance(json.loads(message["payload"]), dict), message["topic"]


def test_topics() -> None:
    assert [m["topic"] for m in MESSAGES] == [
        "homeassistant/sensor/kinect2ha/bodies/config",
        "homeassistant/sensor/kinect2ha/in_room/config",
        "homeassistant/binary_sensor/kinect2ha/hand_raised/config",
        "homeassistant/binary_sensor/kinect2ha/floor_locked/config",
        "homeassistant/sensor/kinect2ha/fps/config",
        "homeassistant/event/kinect2ha/gesture/config",
    ]


def test_only_known_keys() -> None:
    for obj, payload in PAYLOADS.items():
        assert set(payload) <= KNOWN_KEYS, obj
        assert set(payload["dev"]) == KNOWN_DEVICE_KEYS, obj


def test_unique_ids_are_unique_and_neutral() -> None:
    ids = [payload["uniq_id"] for payload in PAYLOADS.values()]
    assert len(set(ids)) == len(ids) == 6
    assert ids == ["kinect2ha_" + obj for obj in PAYLOADS]


def test_one_device() -> None:
    devices = {json.dumps(payload["dev"], sort_keys=True) for payload in PAYLOADS.values()}
    assert len(devices) == 1
    device = PAYLOADS["bodies"]["dev"]
    assert device == {
        "ids": ["kinect2ha"],
        "name": "Kinect",
        "mf": "Microsoft",
        "mdl": "Kinect for Windows v2",
        "sw": "kinect2ha " + program.version(),
        "sa": "",
    }


def test_availability_is_the_last_will_topic() -> None:
    for obj, payload in PAYLOADS.items():
        assert payload["avty_t"] == "kinect2ha/availability", obj
        assert payload["pl_avail"] == "online"
        assert payload["pl_not_avail"] == "offline"


def test_state_and_gesture_topics() -> None:
    for obj, payload in PAYLOADS.items():
        expected = "kinect2ha/gesture" if obj == "gesture" else "kinect2ha/state"
        assert payload["stat_t"] == expected, obj
    assert PAYLOADS["bodies"]["json_attr_t"] == "kinect2ha/state"
    assert PAYLOADS["hand_raised"]["json_attr_t"] == "kinect2ha/state"


def test_templates_read_keys_the_state_message_has() -> None:
    state = json.loads(program.state_document())
    for obj, payload in PAYLOADS.items():
        if "val_tpl" not in payload:
            continue
        keys = re.findall(r"value_json\.([a-z_]+)", payload["val_tpl"])
        assert keys, obj
        for key in keys:
            assert key in state, obj + " reads " + key


def test_the_event_types_are_the_gestures_the_program_sends() -> None:
    assert sorted(PAYLOADS["gesture"]["evt_typ"]) == program.gesture_names()
    assert len(program.gesture_names()) == 7


def test_the_entity_ids_home_assistant_forms() -> None:
    """Device name and entity name, lower-cased and joined: checked on 2026.12.3."""
    assert list(program.declared_entities()) == [
        "sensor.kinect_bodies",
        "sensor.kinect_bodies_in_room",
        "binary_sensor.kinect_hand_raised",
        "binary_sensor.kinect_floor_plane_locked",
        "sensor.kinect_frame_rate",
        "event.kinect_gesture",
    ]


def test_settings_reach_the_topics() -> None:
    conf = {
        "mqtt_base": "home/kinect/",
        "mqtt_discovery_prefix": "ha/",
        "mqtt_node_id": "hall",
        "ha_area": "Study",
    }
    messages = program.discovery(conf)
    assert messages[0]["topic"] == "ha/sensor/hall/bodies/config"
    payload = json.loads(messages[0]["payload"])
    assert payload["stat_t"] == "home/kinect/state"
    assert payload["avty_t"] == "home/kinect/availability"
    assert payload["dev"]["sa"] == "Study"
    # The identifiers do not follow the settings.
    assert payload["uniq_id"] == "kinect2ha_bodies"


@pytest.mark.parametrize("area", ['Tom\'s "den"', "back\\room", "Küche"])
def test_an_area_with_quotes_stays_json(area: str) -> None:
    for message in program.discovery({"ha_area": area}):
        assert json.loads(message["payload"])["dev"]["sa"] == area


# ---------------------------------------------------------------- the messages


def test_the_state_message_is_json_with_these_keys() -> None:
    state = json.loads(program.state_document())
    assert list(state) == [
        "bodies", "in_room", "phantoms", "engaged", "bodies_detail", "zones",
        "hand_raised", "hand", "fps", "floor_ok", "tilt_deg", "sensor_h_m",
        "height_source", "est_h_m", "reason", "link_ok", "uptime_s", "seq", "ts",
        "host", "source",
    ]  # fmt: skip
    assert list(state["zones"]) == ["desk", "bed", "door", "mid", "other"]
    assert list(state["bodies_detail"][0]) == [
        "body", "posture", "zone", "head_m", "x", "z", "range_m", "hand",
    ]  # fmt: skip
    assert state["source"] == "kinect2ha"


def test_the_state_message_with_nobody_and_with_two() -> None:
    assert json.loads(program.state_document([]))["bodies_detail"] == []
    two = [program.body_detail(), program.body_detail(slot="b2", zone="other")]
    state = json.loads(program.state_document(two))
    assert state["bodies"] == 2
    assert state["in_room"] == 1
    assert [body["body"] for body in state["bodies_detail"]] == ["b1", "b2"]


def test_the_gesture_message_is_json_with_these_keys() -> None:
    swipe = json.loads(program.gesture_document(raised=False))
    assert list(swipe) == [
        "event_type", "gesture", "body", "hand", "confidence", "duration_ms",
        "travel_m", "posture", "zone", "x", "z", "engaged", "seq", "ts", "host",
        "source",
    ]  # fmt: skip
    raised = json.loads(program.gesture_document(raised=True))
    extra = [key for key in raised if key not in swipe]
    assert extra == ["conf_tracked", "conf_travel", "conf_margin", "conf_aux", "req_frac"]
    assert raised["event_type"] == raised["gesture"]
    assert raised["event_type"] in PAYLOADS["gesture"]["evt_typ"]


def test_the_version_is_three_numbers() -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+", program.version())
