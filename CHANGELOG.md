# Changelog

## 0.1.0, 2026-12-27

The first public version. It is the program as it ran on one sensor from 2026-09-10 to
2026-11-23, with everything that described that one room and network taken out.

- The compiled defaults are neutral. A config value that is left blank falls back to the
  compiled default, so those defaults no longer hold a room: the sensor is at 0,0 facing
  yaw 180, 1.50 m up, with no tilt, no room outline and no zones. `sensor_height_m` and
  `room_sensor_tilt_deg` are each read in two places; both changed.
- The broker and the REST address default to `homeassistant.local`. The topics start with
  `kinect2ha`, the MQTT client id is `kinect2ha`, and the REST events are `kinect_state` and
  `kinect_gesture`.
- The device is called **Kinect**, with the identifier `kinect2ha` and unique ids that start
  with `kinect2ha_`. No area is suggested unless `ha_area` is set. An installation of an
  earlier, unpublished build gets a second set of entities; remove the old ones.
- The version sent to Home Assistant is `kinect2ha 0.1.0`.
- `kinect2ha.conf.example` explains every one of the 64 keys, states the compiled default
  for each, starts with `dry_run = true`, and shows the three `joints_udp_*` keys, which
  were missing. A key the program no longer reads is gone from it.
- `build.cmd` compiles `src\Kinect2Ha.cs` and names the credentials file MQTT needs.
  `run.cmd` writes its log to `logs\` beside the program.
- An example Home Assistant package: a seated-at-the-desk sensor, a someone-at-the-door
  sensor and two rules that turn a lamp on.
- Documentation: how it works, setup, and what was tested.
- Tests that run without Windows, a privacy audit, and a CI job that compiles the source on
  Windows against a stand-in for Microsoft's assembly.

In code, 26 lines differ from the build that ran: the defaults, identifiers and version
string above, and the name of the namespace. Nothing else in the program's logic changed.
The comments were rewritten where they described the room it ran in.

Not run on a sensor. The CI compiles it on Windows against a stand-in for Microsoft's
assembly; it has not been built against Microsoft's SDK.
[What was tested](docs/tested.md) says what was run on the sensor, with which build.
