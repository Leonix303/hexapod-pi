---
name: hexapod
description: Control the Freenove Big Hexapod robot (Raspberry Pi) over TCP - walk, strafe, turn, stop, pose, balance, ultrasonic distance, battery, LEDs, buzzer, camera head, photo, servo power. Use when the robot should be moved, steered, or queried.
---

# Hexapod (Freenove Big Hexapod Robot Kit for Raspberry Pi)

The `hexapod_*` tools drive the robot through the Freenove TCP server on the Pi (port 5002).
The robot IP is configured in `host.txt` in this skill directory; the CLI `scripts/hexapod.py` reads it.

Connection note: the Freenove server accepts only one client per run, so the chat server keeps one persistent connection and exposes a local bridge. Inside the chat `HEXAPOD_HOST`/`HEXAPOD_PORT` point to that bridge, so `hexapod_status` reports `127.0.0.1:5052` - that is expected and means the robot link is up. The bridge connects to `<host.txt IP>:5002`; if the robot is off or the Freenove server is not running, the error message names the real robot IP.

## Tools

| Tool | What it does |
|---|---|
| `hexapod_status` | Check connection, battery voltage, ultrasonic distance |
| `hexapod_forward(seconds=2)` | Walk forward, stops by itself |
| `hexapod_backward(seconds=2)` | Walk backward |
| `hexapod_left(seconds=2)` / `hexapod_right(seconds=2)` | Strafe sideways |
| `hexapod_turn_left(seconds=2)` / `hexapod_turn_right(seconds=2)` | Turn in place |
| `hexapod_move(x, y, angle?, seconds=2)` | Free move: x -35..35 (right +), y -35..35 (forward +), angle -60..60 |
| `hexapod_stop` | Stop immediately |
| `hexapod_faster` / `hexapod_slower` | Speed one step up/down (2..10, default 5) |
| `hexapod_distance` / `hexapod_battery` | Ultrasonic cm / battery V |
| `hexapod_led(r,g,b)` / `hexapod_led_mode(mode)` | LED color / effect (0 off, 1 solid, 2 wipe, 3 chase, 4 rainbow, 5 rainbow-cycle) |
| `hexapod_buzzer(on)` | Buzzer |
| `hexapod_pose(x,y,z)` / `hexapod_attitude(roll,pitch,yaw)` | Shift / tilt body |
| `hexapod_balance(seconds=5)` | IMU balance mode |
| `hexapod_camera(x,y)` | Pan/tilt camera head (x 50..180, y 0..180) |
| `hexapod_photo` | Grab a JPG from the video stream (port 8002), returns the file path |
| `hexapod_servo(id, angle)` | Single servo 0..31, 0..180 |
| `hexapod_power(on)` | Servo power (off = limp, collapses) |
| `hexapod_sequence(steps=[...])` | Run several actions in ONE call, in order, e.g. `[{"action":"forward","seconds":3},{"action":"backward","seconds":2},{"action":"led","r":0,"g":0,"b":255},{"action":"stop"}]`. Actions: forward, backward, left, right, turn_left, turn_right, move, stop, wait, led, led_mode, buzzer, pose, attitude, balance, camera, servo, power, photo, distance, battery, faster, slower, speed |

## Rules

- Always reply to the user in German.
- If the user asks for more than one action (e.g. "3 s forward, then 2 s back, then blue LED"), use ONE `hexapod_sequence` call instead of many single tool calls - it is much faster.
- Do not read or grep `hexapod.py` or other project files to answer robot questions; the tool descriptions and results contain everything.
- Call `hexapod_status` before the first movement.
- Drive carefully: on tables or near edges use speed 3-4 max and short moves (1-2 s).
- Call `hexapod_stop` after experiments.
- `hexapod_power(false)` only when the robot lies flat.
- Only one client at a time: the Freenove app or another terminal must not be connected.
- The robot relaxes its servos after 10 s without a command.
- Forward = +y, right = +x (same as the official Freenove client). If it moves the other way, tell the user instead of fighting it.
- `hexapod_photo` needs the camera stream (port 8002); with robot_daemon.py photos work any number of times (the old main.py only allowed one per start).
- CLI fallback (same commands): `python <skill-dir>/scripts/hexapod.py <command> --help`.
