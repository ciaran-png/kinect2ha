# How it works

kinect2ha is one C# file, [`src/Kinect2Ha.cs`](../src/Kinect2Ha.cs). It reads body frames
from a Kinect v2 through Microsoft's Kinect for Windows SDK 2.0, works out a few facts about
the people it sees, and publishes them over MQTT. It only publishes: it subscribes to nothing
and calls no Home Assistant action. What to do with the facts is decided in Home Assistant.

- [What it reads](#what-it-reads)
- [What it works out](#what-it-works-out)
- [The room frame and the zones](#the-room-frame-and-the-zones)
- [Entities](#entities)
- [Topics](#topics)
- [The state message](#the-state-message)
- [The gesture message](#the-gesture-message)
- [How quickly it publishes](#how-quickly-it-publishes)
- [When things stop](#when-things-stop)
- [The hand-raise rule](#the-hand-raise-rule)
- [Other ways out: REST and the joint stream](#other-ways-out-rest-and-the-joint-stream)
- [Files it writes and exit codes](#files-it-writes-and-exit-codes)

## What it reads

Only the body frame reader of the SDK is opened (`BodyFrameSource.OpenReader()`). Each
frame, about 30 a second, holds up to six bodies with 25 joints each, the state of both
hands, how well each joint is tracked, and the floor plane the sensor has found. The program
creates no colour, infrared, depth, body-index or audio reader.

## What it works out

| Fact | How |
| --- | --- |
| Bodies | Tracked bodies, phantoms left out. Each gets a slot `b1` to `b6`. A slot is freed `body_forget_ms` after the body was last seen. No identity is kept: someone who leaves and comes back is a new body. |
| In room | Bodies whose zone is not `other`. A new body has the zone `unknown` for about a second and is counted. |
| Zone | The position of the pelvis on the floor (mid-spine or head if the pelvis is not tracked), smoothed, matched to the room outline and the three rectangles. A new zone must hold for `zone_hold_ms`. |
| Posture | The smoothed height of the head above the floor. At or above `stand_height_m`: `standing`. At or below `seat_height_m`: `seated`. Between the two the last answer stays; before the first answer it is `unknown`. A change must hold for `posture_hold_ms`. There is no posture for lying down. |
| Hand raised | See [The hand-raise rule](#the-hand-raise-rule). |
| Gestures | `hand_raised` after 0.5 s, `hand_raised_long` after 2 s, `hands_up` (both hands, 1.5 s), and `swipe_left`, `swipe_right`, `swipe_up`, `swipe_down`. |
| Engaged | A hand raise opens a window of `engage_timeout_ms` for that body. With `require_engage` on, a swipe counts only inside it. |
| Phantoms | The SDK sometimes finds a skeleton in an object. A body older than `phantom_still_ms` whose head moved less than `phantom_move_m` in that time, whose hands were never tracked, and which is not in the `bed` zone, is left out of every other fact. It counts again as soon as it moves. |
| Floor | `floor_ok`: the sensor reports the direction of the floor. `height_source`: `measured` when it also reports its height above it, `configured` when `sensor_height_m` stands in, `none` without a floor. |

## The room frame and the zones

Positions are metres on the floor, `x` and `z`. You give the sensor's position, height and
the direction it faces (`room_sensor_yaw_deg`: 0 looks along -z, 90 along +x, 180 along +z).
With the defaults, sensor at 0,0 and yaw 180:

- `z` is metres in front of the sensor,
- `x` is metres to the sensor's left, which is the right-hand side of a person facing it.

<p align="center">
  <img src="images/room-frame.svg" alt="A made-up room seen from above: the sensor in the middle of one wall, z counting metres in front of it and x metres to its left, with the zones desk, bed and door as rectangles" width="640">
</p>

Each frame, a joint is first levelled with the floor plane the sensor reports, which holds
the sensor's real tilt and roll, and then turned by the configured yaw. When the sensor
reports no floor, `room_sensor_tilt_deg` and `sensor_height_m` are used. **The yaw is never
measured and nothing checks it.** If it is wrong, every published position is turned about
the sensor by the error.

The room outline (`room_poly`) is optional. A body outside it is in zone `other`. Without an
outline everything is in the room.

There are three zones, rectangles `x0,x1,z0,z1`, and their names are fixed in the program:
`desk`, `bed` and `door`. They are checked in that order and the first match wins. A body in
the room and in none of them is in `mid`. Two of the names carry a rule:

- `desk`: a seated body there needs a higher hand for a raise (`desk_seated_extra_margin_m`).
- `bed`: a body there is never dropped as a phantom.

You can use the three slots for other places, keeping those two rules in mind.
[Setup](setup.md#drawing-zones-for-your-room) shows how to draw them from live values.

## Entities

The program announces one device, **Kinect**, with six entities, by MQTT discovery. Home
Assistant forms the entity ids from the device name and the entity names. The ids below are
what Home Assistant 2026.12.3 made in a test instance when the device had no area; with
`ha_area` set, that version put the area name in front (`sensor.study_kinect_bodies`).

| Entity | Entity id | Value | Notes |
| --- | --- | --- | --- |
| Bodies | `sensor.kinect_bodies` | `bodies` | The whole state message is in its attributes |
| Bodies in room | `sensor.kinect_bodies_in_room` | `in_room` | |
| Hand raised | `binary_sensor.kinect_hand_raised` | `hand_raised` | The whole state message is in its attributes. Follows the hand only loosely, see [How quickly it publishes](#how-quickly-it-publishes) |
| Floor plane locked | `binary_sensor.kinect_floor_plane_locked` | `floor_ok` | Diagnostic. On means the floor's direction is known, not that the height was measured |
| Frame rate | `sensor.kinect_frame_rate` | `fps` | Diagnostic |
| Gesture | `event.kinect_gesture` | `event_type` | One event per gesture, with the gesture message in its attributes |

The unique ids are `kinect2ha_bodies`, `kinect2ha_in_room`, `kinect2ha_hand_raised`,
`kinect2ha_floor_locked`, `kinect2ha_fps` and `kinect2ha_gesture`; the device identifier is
`kinect2ha`. Two sensors on one Home Assistant would need two builds with different
identifiers: they are not settings.

## Topics

With the default `mqtt_base = kinect2ha`, `mqtt_discovery_prefix = homeassistant` and
`mqtt_node_id = kinect2ha`:

| Topic | Payload | Retained |
| --- | --- | --- |
| `kinect2ha/availability` | `online` or `offline`. `offline` is also the last will | yes |
| `kinect2ha/state` | The state message, on a change and every `heartbeat_s` | yes |
| `kinect2ha/gesture` | One gesture message per gesture | no |
| `homeassistant/sensor/kinect2ha/bodies/config` | Discovery | yes |
| `homeassistant/sensor/kinect2ha/in_room/config` | Discovery | yes |
| `homeassistant/sensor/kinect2ha/fps/config` | Discovery | yes |
| `homeassistant/binary_sensor/kinect2ha/hand_raised/config` | Discovery | yes |
| `homeassistant/binary_sensor/kinect2ha/floor_locked/config` | Discovery | yes |
| `homeassistant/event/kinect2ha/gesture/config` | Discovery | yes |

MQTT 3.1.1, QoS 0, a clean session, user name and password, no TLS. The client id is
`mqtt_client_id`, a hyphen and the process id. After a lost connection the program tries
again every five seconds and drops what it would have sent in between. Availability and the
discovery messages are sent again on every connect.

## The state message

One JSON document. The values here are made up.

<!-- example: state -->
```json
{"bodies":1,"in_room":1,"phantoms":0,"engaged":"none",
 "bodies_detail":[{"body":"b1","posture":"seated","zone":"desk","head_m":1.10,
                   "x":-1.20,"z":1.50,"range_m":2.40,"hand":"none"}],
 "zones":{"desk":1,"bed":0,"door":0,"mid":0,"other":0},
 "hand_raised":false,"hand":"none","fps":30.0,"floor_ok":true,
 "tilt_deg":10.0,"sensor_h_m":1.50,"height_source":"measured","est_h_m":1.50,
 "reason":"heartbeat","link_ok":true,"uptime_s":60,"seq":7,
 "ts":"2026-01-01T12:00:00.000-05:00","host":"kinect-pc","source":"kinect2ha"}
```

| Key | Meaning |
| --- | --- |
| `bodies` | People tracked, phantoms left out |
| `in_room` | Of those, the ones whose zone is not `other` |
| `phantoms` | Bodies left out as phantoms |
| `engaged` | The slot of the body whose hand raise opened the swipe window, or `none` |
| `bodies_detail` | One entry per person whose head is tracked: `body` (slot), `posture` (`seated`, `standing`, `unknown`), `zone` (`desk`, `bed`, `door`, `mid`, `other`, `unknown`), `head_m` (head height above the floor, smoothed), `x` and `z` (floor position), `range_m` (distance from the sensor), `hand` (`none`, `left`, `right`, `both`). A position that is not known is sent as 0.00 |
| `zones` | How many people are in each zone. A body whose zone is still `unknown` is in none of the five |
| `hand_raised` | Whether anyone's hand is up |
| `hand` | Which: `none`, `left`, `right` or `both` |
| `fps` | Frames a second, over the last two seconds |
| `floor_ok` | The sensor reports the floor's direction |
| `tilt_deg` | The tilt the sensor measured, or the configured one |
| `sensor_h_m` | The sensor's height in use |
| `height_source` | `measured`, `configured` or `none` |
| `est_h_m` | A second estimate of the sensor's height, from tracked feet. Nothing uses it; it is there to check `sensor_h_m` against. 0.00 until feet were seen |
| `reason` | `change` or `heartbeat` |
| `link_ok` | The MQTT connection is up. With `transport = rest`: fewer than five posts to Home Assistant have failed in a row |
| `uptime_s` | Seconds since the program started |
| `seq` | A counter over state and gesture messages |
| `ts` | Local time of the PC |
| `host` | `host_name`, or the computer's name |
| `source` | Always `kinect2ha` |

## The gesture message

A hand raise, with the parts its confidence is made of:

<!-- example: gesture raise -->
```json
{"event_type":"hand_raised","gesture":"hand_raised","body":"b1","hand":"right",
 "confidence":0.79,"conf_tracked":0.71,"conf_travel":0.95,"conf_margin":0.24,
 "conf_aux":0.04,"req_frac":0.71,"duration_ms":520,"travel_m":0.38,
 "posture":"standing","zone":"mid","x":0.10,"z":2.60,"engaged":false,"seq":8,
 "ts":"2026-01-01T12:00:05.000-05:00","host":"kinect-pc","source":"kinect2ha"}
```

A swipe has no such parts:

<!-- example: gesture swipe -->
```json
{"event_type":"swipe_left","gesture":"swipe_left","body":"b1","hand":"right",
 "confidence":0.72,"duration_ms":400,"travel_m":0.45,
 "posture":"standing","zone":"mid","x":0.10,"z":2.60,"engaged":true,"seq":8,
 "ts":"2026-01-01T12:00:05.000-05:00","host":"kinect-pc","source":"kinect2ha"}
```

`event_type` and `gesture` are the same word; Home Assistant's event entity reads the first.
`travel_m` is how far the hand moved. `engaged` says whether the swipe window was already
open for this body when the gesture was sent.

## How quickly it publishes

A state message is sent when something changes, at most once per `state_min_interval_ms`,
and always every `heartbeat_s`. A change is: a new posture, a new zone, a body becoming or
ceasing to be a phantom, a hand raise being sent, or the end of the swipe window.

A person leaving and a hand coming down are not changes by themselves. With the defaults
they can show up to ten seconds late. `Hand raised` therefore turns on quickly and off
slowly, and `Bodies` can stay at its last value for up to ten seconds after the room is
empty.

## When things stop

| What stops | What Home Assistant sees |
| --- | --- |
| The program is stopped with Ctrl+C | It sends `offline` itself, and the entities become unavailable |
| The program is killed, crashes, or its scheduled task is ended | The connection closes and the broker sends the last will. Run on 2026-09-10: the entities read unavailable when they were looked at seven seconds after the kill |
| The PC loses power or network | The broker sends the last will when the keep-alive runs out, about one and a half times `mqtt_keepalive_s`. Not tried |
| **The sensor is unplugged or stops sending frames while the program runs** | **Nothing. Every message is sent from the frame handler, so without frames nothing is published, the broker still reports `online`, and the entities keep their last values.** Read from the code; not tried |

The last row matters for anything that acts on absence. No discovery entry has an expiry, so
Home Assistant does not notice either. To catch it there, compare the `ts` attribute of
`sensor.kinect_bodies` with the clock, or watch `sensor.kinect_frame_rate` for a value that
stops changing.

## The hand-raise rule

All heights are above the floor. A hand is up while all of these hold:

1. it is above the head by `hand_raise_margin_m`, and by `desk_seated_extra_margin_m` more
   for a seated body in the `desk` zone;
2. it is above its own shoulder by `hand_raise_above_shoulder_m`;
3. it climbed at least `hand_raise_min_travel_m` within `hand_raise_travel_window_ms`;
4. the joints named by `hand_raise_required_joints` were usable in at least
   `hand_raise_min_tracked_frac` of the frames of the hold.

Once the hand is up, limits 1 and 2 are lower by `hand_raise_geom_release_m`.

The confidence is 0.10, plus 0.50 for the climb, 0.25 for the joints, 0.15 for the margin
above the head and 0.10 for a tracked shoulder and head, each scaled from 0 to 1. A gesture
below `confidence_floor` is not published. A hand that passes the first limit but not the
others is written to the console and the events file as `[gesture-debug]`, with every rule
it failed.

Swipes are measured in the camera's own axes, not above the floor, and their confidence
runs from 0.6 to 1.0 with the distance.

These rules and numbers were fitted to one person, one mount and a few frames of one raise.
[What was tested](tested.md) says how that went.

## Other ways out: REST and the joint stream

**REST.** With `transport = rest` or `both`, the same two JSON documents are posted to
`<ha_url>/api/events/<state_event>` and `<ha_url>/api/events/<gesture_event>` with a bearer
token read from `token_file`. This creates Home Assistant events, no entities, and has no
last will. It has not been run in this version.

**Joint stream.** Off unless `joints_udp_host` is set. When it is, the program also sends,
for every tracked body and every `joints_udp_every`-th frame, one UDP datagram to that host
and `joints_udp_port`: 17 upper-body joints in room coordinates with their tracking state,
the state of both hands, the body's slot, zone and posture, and the tracking id the SDK gave
the body. Phantoms are sent too, marked. When nobody is tracked, one short datagram a second
says so. The datagrams are JSON, not encrypted, and nothing in this repository receives
them. `dry_run` does not stop the stream.

## Files it writes and exit codes

| File | What |
| --- | --- |
| `events\events-YYYY-MM-DD.jsonl` | Every state message, every gesture, every refused gesture and every phantom change, one JSON line each. This is a record of when people were in the room and where. Nothing deletes it. Folder: `log_dir` |
| `kinect2ha.heartbeat` | One JSON line, written again every `heartbeat_s`: process id, frame rate, counts, messages sent and dropped. Path: `heartbeat_file` |
| `logs\kinect2ha.log` | Everything the program prints, when started through `run.cmd`. Nothing trims it |

| Exit code | Meaning |
| --- | --- |
| 0 | Stopped with Ctrl+C |
| 2 | The config file was not found |
| 3 | `dry_run` is off and there is no `user:pass` in the credentials file (or, for REST, no token) |
| 4 | The SDK returned no sensor object |

`build.cmd` ends with 1 when the compiler is missing, 2 when the SDK's assembly is missing
and 3 when the compile failed. `run.cmd` ends with 1 when the program is not built.
