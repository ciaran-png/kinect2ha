# Setup

From an unopened sensor to entities in Home Assistant, and back out again.

- [What you need](#what-you-need)
- [1. Install the Kinect SDK and connect the sensor](#1-install-the-kinect-sdk-and-connect-the-sensor)
- [2. Check the sensor before this program](#2-check-the-sensor-before-this-program)
- [3. Where to put the sensor](#3-where-to-put-the-sensor)
- [4. Build](#4-build)
- [5. First run, publishing nothing](#5-first-run-publishing-nothing)
- [6. MQTT](#6-mqtt)
- [7. The config](#7-the-config)
- [Drawing zones for your room](#drawing-zones-for-your-room)
- [8. Start it at logon](#8-start-it-at-logon)
- [9. Check that it works](#9-check-that-it-works)
- [The example package](#the-example-package)
- [Removing it](#removing-it)

Where a step is marked *from the notes*, it comes from the setup notes this project started
from and was not checked again for this repository.

## What you need

- **A Kinect v2**: the Kinect for Xbox One sensor, or Kinect for Windows v2.
- **The adapter** for the Xbox One sensor, which gives it 12 V power and a USB 3.0 plug
  (Microsoft's was called Kinect Adapter for Windows; others make the same thing). Kinect for
  Windows v2 came with its own.
- **A 64-bit Windows PC** with a USB 3.0 port and DirectX 11 graphics. *From the notes:*
  Microsoft's page for the SDK names Windows 8 and 8.1, 4 GB of memory, and a built-in
  Intel or Renesas USB 3.0 controller. The PC this was run on has Windows 11 Pro and an
  Intel controller.
- **Microsoft's Kinect for Windows SDK 2.0.** This repository contains none of it. Get it
  from Microsoft:
  [Kinect for Windows SDK 2.0](https://www.microsoft.com/en-us/download/details.aspx?id=44561).
  Its installer shows Microsoft's licence terms; they are Microsoft's, read them there.
- **An MQTT broker** that takes a user name and password over plain TCP, and **Home
  Assistant** with the [MQTT integration](https://www.home-assistant.io/integrations/mqtt/).
  This was run with the Mosquitto add-on of Home Assistant.

The compiler is already on the PC: `csc.exe` of the .NET Framework 4.x that is part of
Windows 10 and 11.

## 1. Install the Kinect SDK and connect the sensor

*From the notes.* The order matters:

1. Install the SDK. Restart.
2. Connect the power supply to the adapter and the adapter to the sensor.
3. Only then plug the USB 3.0 cable into a port on the back of the PC. Not a front port,
   not a hub.
4. Wait a minute. On the first connection the sensor's firmware is updated and Windows may
   see it come and go a few times.

Use the SDK and not also a later "Runtime 2.2" package; the notes warn against mixing them.

## 2. Check the sensor before this program

The SDK installs **SDK Browser (Kinect for Windows) v2.0**. In it:

1. Run **Kinect Configuration Verifier**. It checks the USB controller, the graphics and
   that frames arrive.
2. Run **Body Basics**. Stand in front of the sensor: you should see a skeleton.

kinect2ha uses the same assembly as these two. If Body Basics shows no skeleton, kinect2ha
will not see anyone either.

*From the notes, from a third-party page, and not confirmed on the test PC:* on Windows 11
a sensor that connects and disconnects every few seconds may be helped by turning off
**Enable audio enhancements** for every Kinect entry under Settings, System, Sound, More
sound settings, Recording.

## 3. Where to put the sensor

The SDK's skeleton is made for people seen roughly from the front. *From the notes:* about
1.2 to 1.8 m above the floor, tilted down no more than about 27 degrees, with people between
0.5 and 4.5 m away; closer than about 1.5 m a body is cut off.

The mount this was run on is higher and tilted down more steeply than that, and looks at a
desk from behind the person. Most of what is listed under
[known weak spots](tested.md#known-weak-spots) probably comes from that. A lower, more
frontal mount should do better; that has not been tried.

## 4. Build

Copy this repository to the PC, for example to `C:\kinect2ha`. In a command prompt opened
after the SDK was installed:

```cmd
cd /d C:\kinect2ha
build.cmd
```

`build.cmd` is one compiler line. It finds the SDK through the `KINECTSDK20_DIR` variable
the SDK sets, references the SDK's `Microsoft.Kinect.dll` where the SDK installed it, and
writes `Kinect2Ha.exe` into the folder. Nothing is downloaded.

## 5. First run, publishing nothing

```cmd
run.cmd
```

`run.cmd` copies `kinect2ha.conf.example` to `kinect2ha.conf` if there is none, and appends
everything the program prints to `logs\kinect2ha.log`. The example has `dry_run = true`: the
program tracks and writes its files, and publishes nothing.

Open `logs\kinect2ha.log`. Every ten seconds there is a line like this, and `fps` should be
about 30:

```text
[heartbeat] {"pid":4321,"fps":30.0,"bodies":1,"in_room":1,"phantoms":0,"sent":6,"dropped":0,"link_ok":false,"dry_run":true,"uptime_s":60,"ts":"2026-01-01T12:00:00.000-05:00"}
```

`link_ok` is false as long as `dry_run` is on: nothing is connected.

`[kinect2ha] no Kinect sensor` and exit code 4 mean the SDK gave the program no sensor. Stop
the program with Ctrl+C in its window. To see the lines in the window, start
`Kinect2Ha.exe kinect2ha.conf` by itself.

**The program must run in the session of a logged-on user.** A program started as a service
or over a remote shell does not get frames from the sensor.

## 6. MQTT

1. In Home Assistant, have the MQTT integration set up and create a user for this program
   (with the Mosquitto add-on, a Home Assistant user will do).
2. On the PC, in the folder of the program, write one line into `mqtt_creds.txt`:

   ```text
   user:password
   ```

3. Limit who can read it:

   ```cmd
   icacls mqtt_creds.txt /inheritance:r /grant:r "%USERNAME%:R" /grant:r "Administrators:F"
   ```

The connection is plain MQTT without TLS. The user name, the password and the data cross
your network unencrypted.

## 7. The config

Edit `kinect2ha.conf`. [`kinect2ha.conf.example`](../kinect2ha.conf.example) explains every
key. For a first run only four lines matter:

```ini
mqtt_host       = homeassistant.local
sensor_height_m = 1.50
ha_area         =
dry_run         = false
```

- `mqtt_host`: the name or address of your broker.
- `sensor_height_m`: **measure it**, floor to sensor. On the test mount the SDK reported the
  floor's direction but not its distance; then every height, and so seated or standing,
  rests on this number. The `height_source` attribute says which is in use.
- `ha_area`: leave it blank at first, see [Entities](how-it-works.md#entities).
- `dry_run = false` starts publishing.

Three things about the file that are easy to miss:

- **No comment after a value.** `heartbeat_s = 10 # seconds` is not read as 10; the number
  falls back to the default without a message.
- **A blank on/off value means off.** `dry_run =` publishes.
- The file is read when the program starts. Restart the program after a change.

Restart `run.cmd`. In Home Assistant, under Settings, Devices & services, MQTT, there is now
a device **Kinect** with six entities.

## Drawing zones for your room

Zones are rectangles on the floor, in metres. The quickest way to get the numbers is to read
them off the program.

<p align="center">
  <img src="images/room-frame.svg" alt="A made-up room seen from above with the sensor in the middle of one wall and three rectangles for the zones desk, bed and door" width="640">
</p>

1. Leave `room_sensor_x = 0.0`, `room_sensor_z = 0.0` and `room_sensor_yaw_deg = 180.0`.
   Then `z` is metres in front of the sensor and `x` is metres to the sensor's left. Leave
   the zones blank.
2. Run the program. Stand or sit in each place you care about for ten seconds, at its
   corners if it is large, and note `x` and `z`. They are in the `bodies_detail` attribute
   of `sensor.kinect_bodies` in Home Assistant, and in the `events` file on the PC.
3. Make each rectangle from the smallest and largest `x` and `z` you read, with about
   0.3 m to spare, in the order `x0,x1,z0,z1`:

   ```ini
   zone_desk = -1.9,-0.5,0.8,2.3
   zone_bed  = 0.3,1.9,2.4,4.4
   zone_door = -1.9,-0.9,3.9,4.5
   ```

   These are the numbers of the made-up room in the picture. The names `desk`, `bed` and
   `door` are fixed, and two of them carry a rule: see
   [The room frame and the zones](how-it-works.md#the-room-frame-and-the-zones).
4. Set `room_poly` only if the sensor sees into another room through a door. Give the
   corners of your room in order, `x,z;x,z;...`:

   ```ini
   room_poly = -2.0,0.0;2.0,0.0;2.0,4.5;-2.0,4.5
   ```

5. While you are there, read `head_m` standing and seated, and set `stand_height_m` and
   `seat_height_m` between the two readings.
6. Restart the program. If you move or turn the sensor, do all of this again: the zones are
   positions relative to the sensor.

Drawing zones from live values, not from a floor plan, also covers a yaw that is a little
off: the zones are then wrong by the same amount as the positions they are compared with.

## 8. Start it at logon

A scheduled task that runs `run.cmd` when you log on, as it was set up on the test PC.
Open the command prompt and PowerShell with *Run as administrator* for this step. If Windows
asks for a different account to do that, replace `%USERNAME%` with the user who will be
logged on.

```cmd
schtasks /Create /TN Kinect2Ha /TR "C:\kinect2ha\run.cmd" /SC ONLOGON /RU "%USERNAME%" /IT /RL HIGHEST /F
```

Then, in PowerShell, so that Windows does not end it after three days or on battery:

```powershell
$t = Get-ScheduledTask -TaskName Kinect2Ha
$t.Settings.ExecutionTimeLimit = "PT0S"
$t.Settings.MultipleInstances  = "IgnoreNew"
$t.Settings.DisallowStartIfOnBatteries = $false
$t.Settings.StopIfGoingOnBatteries     = $false
Set-ScheduledTask -InputObject $t
```

Start it now with `schtasks /Run /TN Kinect2Ha` and stop it with
`schtasks /End /TN Kinect2Ha`.

After a restart of the PC nothing runs until that user has logged on. A session that was
then disconnected is enough.

## 9. Check that it works

- The device **Kinect** has six entities and none is unavailable.
- **Bodies** goes to 1 when you walk in, and back to 0 within about ten seconds of leaving.
- With zones set, your zone in `bodies_detail` changes about a second after you move.
- Sit, then stand: `posture` follows after about a second and a half.
- End the task. All six entities become unavailable. Start it again: they come back.

## The example package

[`examples/home-assistant/kinect.yaml`](../examples/home-assistant/kinect.yaml) adds a
"seated at the desk" sensor, a "someone at the door" sensor and two rules that turn a lamp
on. Nothing in it turns anything off. Its header says how to install it and which entity
ids to check.

## Removing it

1. End and delete the task, in a command prompt run as administrator:

   ```cmd
   schtasks /End /TN Kinect2Ha
   schtasks /Delete /TN Kinect2Ha /F
   ```

2. Remove what the program left with the broker. The discovery messages, the state and the
   availability are retained, so the entities would stay in Home Assistant, unavailable.
   Publish an empty retained message to each topic, for example with `mosquitto_pub`:

   ```sh
   for topic in \
     homeassistant/sensor/kinect2ha/bodies/config \
     homeassistant/sensor/kinect2ha/in_room/config \
     homeassistant/sensor/kinect2ha/fps/config \
     homeassistant/binary_sensor/kinect2ha/hand_raised/config \
     homeassistant/binary_sensor/kinect2ha/floor_locked/config \
     homeassistant/event/kinect2ha/gesture/config \
     kinect2ha/state \
     kinect2ha/availability
   do
     mosquitto_pub -h homeassistant.local -u USER -P PASSWORD -r -n -t "$topic"
   done
   ```

3. Delete the folder on the PC. It holds `mqtt_creds.txt` with the password, the `events`
   folder with the record of who was where and when, and `logs`.
4. Remove `kinect.yaml` from `/config/packages/` if you installed it, and restart Home
   Assistant.
5. Delete the MQTT user you made for the program.
6. The SDK is removed like any Windows program, under Settings, Apps.
