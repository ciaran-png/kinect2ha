# What was tested

Everything on hardware below comes from one Kinect v2 on one PC (Windows 11 Pro) in one
room, with one person, between 2026-09-10 and 2026-11-23. The sensor was mounted high,
tilted down more steeply than the [setup advice](setup.md#3-where-to-put-the-sensor)
suggests, and looked at a desk from behind the person sitting at it. The evidence is the
notes written during those sessions: log lines, Home Assistant states and counts taken at
the time.

- [This version has not been run on a sensor](#this-version-has-not-been-run-on-a-sensor)
- [Run on the sensor](#run-on-the-sensor)
- [Checked without a sensor](#checked-without-a-sensor)
- [Known weak spots](#known-weak-spots)
- [Not run at all](#not-run-at-all)
- [Seen in the code, not changed](#seen-in-the-code-not-changed)

## This version has not been run on a sensor

The program was last built and run on 2026-11-23. Version 0.1.0 differs from that build in
26 lines of code: the defaults that described one room and one network, the identifiers
sent to Home Assistant, and the version string ([CHANGELOG](../CHANGELOG.md) lists them).
**Version 0.1.0 as it is in this repository has not been run on a sensor, and has not been
built against Microsoft's SDK.** The Windows job in
[`.github/workflows/ci.yml`](../.github/workflows/ci.yml) compiles it with the compiler that
comes with Windows, against a stand-in for Microsoft's assembly, then starts it without a
sensor and checks that it says so and ends. That job passed on 2026-12-27. It shows that the
source compiles, not that the program works with a sensor.

What changed in behaviour for someone using the defaults: the topics (`kinect2ha/...`), the
unique ids and so the entities, the device name, and a room frame with no outline and no
zones until you set them.

## Run on the sensor

| Date | What was seen |
| --- | --- |
| 2026-09-10 | First run. The sensor was found, MQTT connected at the first try, 30.1 frames a second |
| 2026-09-10 | The SDK reported the floor's direction but a height of zero, which put heads below the floor and made every posture `seated`. The program was changed to treat direction and height separately and to fall back to `sensor_height_m`; after that heads read above the floor, with `height_source: configured` |
| 2026-09-10 | A `hand_raised_long` gesture arrived at Home Assistant's event entity. This shows the path from the program to Home Assistant; it says little about recognition, see below |
| 2026-09-10 | One person seated in the desk zone; a separate presence sensor at that desk agreed |
| 2026-09-10 | A Home Assistant rule on "seated at the desk for 30 s" turned lights on, twice |
| **2026-09-10** | **The program was killed. Seven seconds later the entities read unavailable, not zero or off. They were back within twelve seconds of the restart** |
| 2026-09-10 | The phantom filter running: a real person was kept as a person throughout. No phantom was in view, so none was removed |
| 2026-09-11 | Eight minutes of typing at the desk: no gesture published (before the change, 47 in the eight minutes that were reported). That was the first rebuild of the rules, which also refused real raises, see below |
| 2026-09-11 | Posture went from `seated` to `standing` when the person at the desk stood up |
| 2026-11-23 | The build with the joint stream was swapped in after 29 minutes of running beside the old one. Home Assistant showed the entities unavailable for 3.0 seconds during the swap, then 30.0 frames a second |

Home Assistant was 2026.8.3 at the first of these sessions. The broker was the Mosquitto
add-on.

## Checked without a sensor

| What | How |
| --- | --- |
| The room frame | A round trip of six room points through camera space and back, on the floor-plane path and the tilt fallback, done in 2026-09 for the program and repeated in [`tests/test_room.py`](../tests/test_room.py) on a Python port of the same formulas |
| The climb measurement of the hand-raise rule | [`selftest/TravelProbe.cs`](../selftest/TravelProbe.cs) runs the program's own two functions on nine made-up tracks. 9 of 9 on 2026-09-11. The Windows job of the CI builds and runs it |
| The hand-raise rules against logged frames | A replay of the frames logged on 2026-09-11: 0 of 91 typing frames and 5 of 14 frames of one real raise passed every rule. The log is not in this repository |
| The discovery messages | Fed to Home Assistant 2026.12.3 in a test instance on 2026-12-27: six entities with the ids in [How it works](how-it-works.md#entities), values following a state message, unavailable on `offline`. The messages were worked out from the source text by [`tests/program.py`](../tests/program.py), not sent by the program |
| The example package | Loaded into the same test instance: both sensors and both rules behaved as their comments say, with a stand-in for the lamps |
| The example config | Read through a Python port of the program's parser: every key is one the program reads, every number reads as a number, every value is the compiled default ([`tests/test_config.py`](../tests/test_config.py)) |

## Known weak spots

**Gestures are not reliable.** The person who ran this for two months says of the gestures
that they "weren't super reliable", and the notes agree:

- On 2026-09-11 the events file held 496 gestures for the day. Nearly all were false: a hand
  resting on a keyboard, and an arm of someone lying down.
- The rules were rebuilt that day. With the first rebuild, typing no longer set them off,
  but it refused 141 of 141 candidates in 27 minutes, a deliberate raise among them.
- After a second change a real raise passed every rule but one: the joints the rule needs
  were usable in 0.33 of the frames, and 0.50 was required. On that install
  `hand_raise_min_tracked_frac` was then set to 0.00. **No successful raise is recorded
  after that.** The default in this repository is still 0.50.
- The gesture that arrived on 2026-09-10 was a seated person at the desk with a confidence
  of 0.61, the same pattern as the false ones of the next day.
- In Home Assistant the rules that acted on gestures were left switched off.
- **No swipe was ever seen**, so left and right are unconfirmed. `hands_up` was not tried
  after the rebuild.
- The thresholds were fitted to one person, one mount and 14 frames of one raise.

If you want gestures, treat every number under "hand raise" and "swipes" in the config as a
starting point, and read the `[gesture-debug]` lines.

**Posture is good near the sensor only.** On the test mount the head read about 0.1 m low
at the desk and much lower far across the room, where a standing person was reported as
`seated`. Not fixed. Set the two posture heights from your own readings, at the distance
you care about.

**Counting more than one person is not written up.** Every result above has one person in
it. The program tracks up to six.

**Positions depend on a yaw nothing checks.** On the test install the configured yaw was
found, two months in, to be well off, so every published `x` and `z` was turned about the
sensor by the same angle. The zones still matched, because they had been drawn from
positions the program reported. Draw yours the same way.

**Phantoms.**

- Removing a phantom has not been seen on the sensor: when the filter was watched, no
  phantom was in view.
- A phantom counts as a person for its first `phantom_still_ms` (20 s).
- A phantom in the `bed` zone is never removed. That is on purpose: without it, someone
  lying still asleep would be dropped.
- Outside the `bed` zone, a person who keeps still for 20 s and whose hands were never
  tracked is dropped until they move.

**The last will covers the program, not the sensor.** If the sensor is unplugged while the
program runs, the entities keep their last values and stay available. See
[When things stop](how-it-works.md#when-things-stop). After a power cut or a lost network
the broker needs the keep-alive to run out first; only a killed program was tried.

**Hand raised and Bodies drop late.** Up to `heartbeat_s` after the hand came down or the
person left.

**The floor's distance was never measured on the test mount.** The SDK reported its
direction only, so all heights there rested on `sensor_height_m`.

## Not run at all

- Version 0.1.0 itself, see the top of this page.
- The REST lane (`transport = rest` or `both`) in the current version.
- Someone typing, watched live, with the hand-raise rules as they are now.
- A start by the logon trigger.
- A sensor unplugged while the program runs.
- A power cut or a lost network.
- Two or more people, as a written-up test.
- A mount as the setup advice has it: lower, less tilt, people seen from the front.
- A night with someone in the `bed` zone after the change that keeps them from being
  dropped.
- Any Kinect other than the one sensor, any PC other than the one PC.

## Seen in the code, not changed

Read from the source while preparing this version. None was changed, because nothing here
could be compiled.

- **A swipe after a published hand raise is rejected with the default settings.** A swipe
  counts only within `engage_timeout_ms` (6 s) of a raise. The published raise also starts
  `gesture_cooldown_ms` (10 s), which holds back every gesture but the two raises. The
  cooldown is the longer of the two, so the swipe falls inside it. To try swipes, set
  `gesture_cooldown_ms` below `engage_timeout_ms`, or `require_engage = false`.
- The MQTT thread starts before the list of discovery messages is filled. A very fast first
  connection could send an incomplete list until the next reconnect. Not seen.
- With `transport = both`, `link_ok` reports MQTT only.
- If all six slots are taken, a seventh body shares `b1`.
- A body whose head joint is not tracked is counted in `bodies` but not in `in_room`, the
  zones or `bodies_detail`.
- The events files and the log grow without limit.
- A number in the config that cannot be read falls back to its default without a message.
