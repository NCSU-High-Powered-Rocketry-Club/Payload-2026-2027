# Payload 2026-2027

ROS 2 Jazzy workspace (Ubuntu 24.04).

| Package | Purpose |
|---|---|
| `payload_drivetrain` | Xbox arcade drive and wheel encoder feedback |
| `payload_bringup` | Launches Xbox teleoperation and optional encoder feedback |

## Build and run

```bash
rosdep install --from-paths src --ignore-src -y
colcon build --symlink-install
source install/setup.bash
ros2 launch payload_bringup bringup.launch.py
```

## Wheel encoders

When feedback is enabled, `DrivetrainNode` creates one `WheelEncoder` per motor.
Each wheel tracks its own position and velocity and owns one `LS7866C` counter.
The node shares one I²C connection per bus and publishes the wheels together in
front-left, front-right, back-left, back-right order. If a read fails, the node
skips that poll and measures the next interval from the last complete sample.

Use `encoder.poll()` for a single wheel or pass the wheels individually to
`WheelEncoder.poll_all(front_left, front_right, back_left, back_right)` for a
synchronized sample. Both return `True` on success. `get_position()` and
`get_velocity()` read the cached sample without additional I²C transactions.
Velocity is `None` until the second successful poll.

Fill in the four `WheelEncoderConfig` entries in
[`constants.py`](src/payload_drivetrain/payload_drivetrain/constants.py) with the
Linux I²C bus number, LS7866C address, and effective counts per wheel revolution.
The count per revolution includes x4 decoding and any gearing between the
encoder and the wheel. Flip a wheel's `direction` if its reported angle decreases
when you turn the wheel forward.

After rebuilding and sourcing the workspace, enable encoder polling with:

```bash
ros2 launch payload_bringup bringup.launch.py enable_encoders:=true
```

In a second shell with the workspace sourced, inspect the drivetrain's encoder
feedback:

```bash
ros2 topic echo /joint_states
```

The node publishes continuous wheel angles in radians and angular velocity in
rad/s at 25 Hz by default. The first sample sets the zero-angle reference. Turn
one wheel forward by hand and check that its reported angle increases by about
6.28 rad for one full revolution.

## Dev tooling

uv is used only for dev tooling (ruff); ROS dependencies come from rosdep/apt.

```bash
uv sync
uv run ruff check . && uv run ruff format .
colcon test --packages-select payload_drivetrain
```
