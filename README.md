# kinect2ha

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

A small Windows program that turns a Kinect v2 (the Xbox One Kinect with the PC adapter)
into room-presence entities in Home Assistant: how many people are in the room, which zone
each is in, and whether they are seated or standing. It reads the skeletons Microsoft's
Kinect SDK tracks, publishes facts about them over MQTT with Home Assistant discovery, and
sends no images.

<p align="center">
  <img src="docs/images/room-frame.svg" alt="A made-up room seen from above: the sensor in the middle of one wall, positions counted in metres in front of it and to its left, and three rectangles for the zones desk, bed and door" width="640">
  <br>
  <sub>The room frame, drawn for a made-up room. Zones are rectangles you set in a config file.</sub>
</p>

## Contents

- [What you get in Home Assistant](#what-you-get-in-home-assistant)
- [What works and what does not](#what-works-and-what-does-not)
- [What you need](#what-you-need)
- [Quick start](#quick-start)
- [Example package](#example-package)
- [Limits](#limits)
- [Privacy](#privacy)
- [How it works](#how-it-works)
- [Development](#development)
- [Credits](#credits)
- [License and disclaimer](#license-and-disclaimer)

## What you get in Home Assistant

One device, **Kinect**, with six entities. They appear by MQTT discovery; no Home Assistant
config file is needed for them.

| Entity | What it is |
| --- | --- |
| `sensor.kinect_bodies` | People tracked. Its attributes hold everything else: for each person a zone, a posture (`seated`, `standing`), the head height and the position on the floor; a count for each zone; and whether the sensor sees the floor |
| `sensor.kinect_bodies_in_room` | People inside the room outline you set |
| `binary_sensor.kinect_hand_raised` | A hand is up |
| `binary_sensor.kinect_floor_plane_locked` | Diagnostic: the sensor reports the floor's direction |
| `sensor.kinect_frame_rate` | Diagnostic: frames a second, 30 when all is well |
| `event.kinect_gesture` | `hand_raised`, `hand_raised_long`, `hands_up` and four swipes |

When the program stops, the broker reports it offline and all six become unavailable, so a
stopped program does not read as an empty room.

The entity ids are the ones Home Assistant makes from the device and entity names when the
device has no area. [How it works](docs/how-it-works.md#entities) has the details, the
topics and the full list of attributes with example messages.

## What works and what does not

All of this comes from one sensor on one PC in one room, with one person, between 2026-09-10
and 2026-11-23. [What was tested](docs/tested.md) has the dates and the evidence.

**Version 0.1.0 itself has not been run on a sensor.** It is the program that ran there with
its defaults made neutral: 26 lines of code changed. The Windows job of the CI compiles it
with the compiler that comes with Windows, against a stand-in for Microsoft's assembly, and
starts it without a sensor. It has not been built against Microsoft's SDK.

**Works well, for one person within a few metres of the sensor**

- **Counting and placing.** One person was counted and placed in the right zone, and the
  result agreed with a separate sensor at the same desk (2026-09-10).
- **Seated or standing**, near the sensor: posture followed a person from seated to standing
  at the desk (2026-09-11).
- **Unavailable when the program stops.** The program was killed, and seven seconds later
  the entities read unavailable, not zero. They were back within twelve seconds of the
  restart (2026-09-10).
- **Running as a scheduled task.** It ran as a task set to start at logon, and on
  2026-11-23, ten weeks after the first run, it was in use at 30 frames a second. The
  starts in the notes were made by hand; a start by a logon is not recorded.

**Does not work reliably**

- **Gestures.** The person who ran it says they "weren't super reliable". On one day the
  log held 496 gestures, nearly all false: a hand resting on a keyboard, an arm of someone
  lying down. The rules were rebuilt twice. The first rebuild stopped the false raises from
  typing but refused real raises too. The rules in this version were checked against typing
  only in logged frames: 0 of 91 typing frames passed. No live check with someone typing is
  recorded. One real raise tried live was refused by a single rule, and no successful raise
  is recorded after the last change. No swipe was ever seen. Treat the gesture entity as an
  experiment.
- **Posture far from the sensor.** Head height read lower with distance, and a standing
  person across the room was reported as seated.
- **Phantoms.** The SDK sometimes sees a skeleton in an object. A filter drops bodies that
  never move and never show a hand, after twenty seconds. It has not been seen removing one
  on the sensor, it also drops a real person who keeps that still outside the `bed` zone,
  and it never removes anything inside it.

**Not tested**

- More than one person, as a written-up test.
- **The sensor being unplugged while the program runs.** From the code: the entities keep
  their last values and stay available. The offline report covers the program stopping, not
  the sensor. See [When things stop](docs/how-it-works.md#when-things-stop).
- A power cut or a lost network (the broker reports it after about 45 seconds, by design).
- A lower, less tilted mount that sees people from the front, as
  [Setup](docs/setup.md#3-where-to-put-the-sensor) suggests. The one used is higher and
  steeper, and behind the person at the desk; that probably explains most of the weak spots.
- Sending to Home Assistant over REST instead of MQTT.

## What you need

- A Kinect v2: the Kinect for Xbox One sensor with a PC adapter (12 V power and USB 3.0), or
  Kinect for Windows v2.
- A 64-bit Windows PC with DirectX 11 graphics and a USB 3.0 port. Microsoft's page for the
  SDK asks for a built-in Intel or Renesas USB 3.0 controller, so check that before buying
  an adapter. That page names Windows 8 and 8.1; this was run on Windows 11 Pro.
- Microsoft's **Kinect for Windows SDK 2.0**, from
  [Microsoft's download page](https://www.microsoft.com/en-us/download/details.aspx?id=44561).
  This repository contains none of Microsoft's files: no SDK installer and no
  `Microsoft.Kinect.dll`. `build.cmd` references the assembly where the SDK installed it.
- An MQTT broker with a user name and password, and Home Assistant with the
  [MQTT integration](https://www.home-assistant.io/integrations/mqtt/). It was run with the
  Mosquitto add-on and Home Assistant 2026.8.3; the discovery messages were also checked
  against 2026.12.3.

No Visual Studio, no .NET SDK and no package manager: the program is one C# file, built by
the compiler that is part of Windows.

The SDK, the .NET Framework, the broker and Home Assistant each come under their makers' own
terms, linked under [Credits](#credits).

## Quick start

[Setup](docs/setup.md) has every step with its checks. In short:

1. Install the Kinect SDK, restart, connect the sensor's power and then its USB cable. Check
   it with **Body Basics** from the SDK Browser: you should see your skeleton.
2. Copy this repository to the PC, for example to `C:\kinect2ha`, and build:

   ```cmd
   build.cmd
   ```

3. Run it once without publishing. `run.cmd` copies the example config, which has
   `dry_run = true`:

   ```cmd
   run.cmd
   ```

   `logs\kinect2ha.log` should show a `[heartbeat]` line every ten seconds with about 30
   frames a second.
4. Put the MQTT user name and password on one line, `user:password`, in `mqtt_creds.txt`
   beside the program. In `kinect2ha.conf`, set `mqtt_host`, measure and set
   `sensor_height_m`, and set `dry_run = false`. Start `run.cmd` again.
5. In Home Assistant, the device **Kinect** appears under the MQTT integration.
6. [Draw zones for your room](docs/setup.md#drawing-zones-for-your-room) from the positions
   the program reports, and [start it at logon](docs/setup.md#8-start-it-at-logon).

The program has to run in the session of a logged-on Windows user. Started as a service or
over a remote shell it gets no frames.

## Example package

[`examples/home-assistant/kinect.yaml`](examples/home-assistant/kinect.yaml) is a short
Home Assistant package on top of the entities: a "seated at the desk" sensor, a "someone at
the door" sensor, and two rules that turn a lamp on after dark. Both sensors become
unavailable with the program. Nothing in the file turns anything off or touches heating,
cooling, covers or locks; with a sensor that can miscount, that is a good rule to keep.

## Limits

- **Windows only**, and one sensor per PC, as the SDK has it.
- **Up to six people, and nobody is recognised.** A person who leaves and comes back is a
  new body. Slots `b1` to `b6` are reused.
- **Three zones with fixed names**: `desk`, `bed` and `door`, each a rectangle. `desk` makes
  a hand raise stricter for a seated person; `bed` keeps a still body from being dropped as
  a phantom. Everything else in the room is `mid`.
- **Seated or standing only.** There is no posture for lying down.
- **The direction the sensor faces is a number you give.** Tilt and roll are measured; the
  yaw is not, and nothing checks it. If the sensor is turned, positions turn with it.
- **Slow to notice someone leaving.** A person leaving, or a hand coming down, can show up
  to ten seconds late.
- **MQTT without TLS.** The user name, the password and the data cross your network
  unencrypted.
- **The config is read at start.** A comment after a value, or a number the program cannot
  read, silently gives the default. `kinect2ha.conf.example` says how the file is read.
- **Its files grow.** Nothing trims the events files or the log.
- **Not built for anything that matters.** It counts wrong sometimes. Do not hang a lock, a
  heater or an alarm on it.

## Privacy

What the program does, from its source:

- **It opens the body stream of the sensor and no other.** No colour, infrared, depth or
  sound is read by this program, and no image is stored or sent, with any setting.
- **It connects to the hosts in your config and to nothing else**: your MQTT broker and, if
  you choose the REST lane, your Home Assistant. There is no update check and no telemetry
  in it. If those hosts are on your network, everything stays on your network.
- **What it sends** is in [How it works](docs/how-it-works.md#the-state-message): counts,
  and for each person a slot number, a zone, a posture, a head height, a position on the
  floor and a distance from the sensor. Each message also carries the name of the PC, unless you set `host_name`.
- **One setting sends more.** With `joints_udp_host` set, the program also sends the
  positions of 17 upper-body joints of every tracked person, about 30 times a second, with
  the state of both hands and the SDK's tracking id, as unencrypted UDP to the host you
  name. It is off unless you set it, and it is still not an image. `dry_run` does not stop
  it.
- **What it keeps on the PC**: `events\events-YYYY-MM-DD.jsonl`, with every state and
  gesture message and every gesture it refused. That is a record of when people were in the room
  and where they were. Nothing deletes it; delete it yourself. `logs\kinect2ha.log`, written
  when it is started with `run.cmd`, has the number of people every ten seconds and each
  gesture with its position; nothing trims it. `kinect2ha.heartbeat` holds only the latest
  counts.
- **What stays elsewhere**: the broker keeps the last state message, and Home Assistant
  records the entities as it does any others.
- **Nobody is identified.** The program holds no faces or names. The head height it reports
  for each person is close to body height when they stand, and it is in the state messages
  and in the events file. A body's slot is forgotten ten seconds after it was last seen.

Microsoft's SDK and its sensor service are separate software with terms of their own.

## How it works

[docs/how-it-works.md](docs/how-it-works.md): what is read, how zones and posture are worked
out, the entities, the topics, the messages, and what happens when the program or the sensor
stops.

## Development

The program is built on Windows only. What can be checked elsewhere is checked by Python
tests that read the files of the repository:

```sh
python -m pip install -r requirements_test.txt
python -m pytest
python scripts/audit_no_secrets.py
```

- The example config is read through a Python port of the program's own parser
  (`tests/conf_port.py`), which repeats the C# rule for rule and says so. The room frame is
  checked on a port as well (`tests/room_port.py`). Each port carries a fingerprint of the
  C# class it repeats, and a test fails when that class changes.
- The discovery messages are worked out from the source text and checked as JSON; the
  example package may only name entities the program announces.
- `scripts/audit_no_secrets.py` fails on network addresses outside the documentation ranges,
  hardware addresses, home folder paths and, given `--private-values FILE`, on any value
  listed in a file you keep outside the repository.
- [`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs these on Ubuntu, and on
  Windows compiles the program against
  [`tests/stubs/Microsoft.Kinect.Stub.cs`](tests/stubs/Microsoft.Kinect.Stub.cs), a stand-in
  that declares only the types and members the program names. That shows that the source
  compiles. It does not show that it works with a sensor.
- `selftest/TravelProbe.cs` checks one measurement of the hand-raise rule with the program's
  own code. It needs the compiler and no sensor.

The source is C# 5 on purpose: that is what the compiler that comes with Windows accepts.

## Credits

- Microsoft's [Kinect for Windows SDK 2.0](https://www.microsoft.com/en-us/download/details.aspx?id=44561)
  does the hard part: it finds the people and their joints. It is used as Microsoft
  published it, and its licence terms are shown by its installer.
- The compiler is `csc.exe` of the [.NET Framework](https://learn.microsoft.com/en-us/dotnet/framework/),
  which is part of Windows and comes under Windows' terms.
- [Home Assistant](https://www.home-assistant.io/) and its MQTT discovery.
- [Eclipse Mosquitto](https://mosquitto.org/), the broker it was run with.

## License and disclaimer

[MIT](LICENSE).

This project is not affiliated with, endorsed by or supported by Microsoft. Kinect, Xbox and
Windows are trademarks of the Microsoft group of companies. It is not affiliated with Home
Assistant or Eclipse Mosquitto either.
