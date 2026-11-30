"""Hardware wiring and operating defaults for the Payload rover drivetrain."""

from dataclasses import dataclass

MOTORON_I2C_ADDRESS = 0x10
FRONT_MOTORON_BUS = 3
BACK_MOTORON_BUS = 1
LEFT_MOTOR_CHANNEL = 1
RIGHT_MOTOR_CHANNEL = 2
INVERT_FRONT_LEFT = False
INVERT_FRONT_RIGHT = True
INVERT_BACK_LEFT = False
INVERT_BACK_RIGHT = True
MOTORON_MAX_ACCELERATION = 200
MOTORON_MAX_DECELERATION = 300

DEFAULT_THROTTLE_AXIS = 1
DEFAULT_TURN_AXIS = 3
DEFAULT_DEADBAND = 0.05
DEFAULT_MAX_SPEED = 800
JOY_TIMEOUT_SEC = 0.5
JOY_WATCHDOG_PERIOD_SEC = 0.1

DEFAULT_ENCODER_POLL_RATE_HZ = 25.0
ENCODER_QUADRATURE_MODE = "x4"
ENCODER_COUNTER_BITS = 32
ENCODER_WARNING_THROTTLE_SEC = 5.0


@dataclass(frozen=True)
class WheelEncoderConfig:
    """Wiring and calibration for one wheel encoder."""

    joint_name: str
    bus: int | None = None
    address: int | None = None
    counts_per_wheel_revolution: float | None = None
    direction: int = 1


# Fill in each bus, address, and effective x4 count per wheel revolution.
# Change direction to -1 if the raw count decreases when that wheel turns forward.
WHEEL_ENCODERS = (
    WheelEncoderConfig("front_left_wheel_joint"),
    WheelEncoderConfig("front_right_wheel_joint"),
    WheelEncoderConfig("back_left_wheel_joint"),
    WheelEncoderConfig("back_right_wheel_joint"),
)
