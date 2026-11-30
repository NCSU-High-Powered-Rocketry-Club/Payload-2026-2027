"""Drive the rover from joystick commands and publish wheel encoder feedback."""

from contextlib import ExitStack
from math import isfinite
from time import monotonic_ns

import motoron
import rclpy
from rcl_interfaces.msg import ParameterDescriptor
from rclpy.callback_groups import MutuallyExclusiveCallbackGroup
from rclpy.executors import ExternalShutdownException, MultiThreadedExecutor
from rclpy.node import Node
from sensor_msgs.msg import JointState, Joy

from payload_drivetrain.arcade import arcade_drive
from payload_drivetrain.constants import (
    BACK_MOTORON_BUS,
    DEFAULT_DEADBAND,
    DEFAULT_ENCODER_POLL_RATE_HZ,
    DEFAULT_MAX_SPEED,
    DEFAULT_THROTTLE_AXIS,
    DEFAULT_TURN_AXIS,
    ENCODER_WARNING_THROTTLE_SEC,
    FRONT_MOTORON_BUS,
    INVERT_BACK_LEFT,
    INVERT_BACK_RIGHT,
    INVERT_FRONT_LEFT,
    INVERT_FRONT_RIGHT,
    JOY_TIMEOUT_SEC,
    JOY_WATCHDOG_PERIOD_SEC,
    LEFT_MOTOR_CHANNEL,
    MOTORON_I2C_ADDRESS,
    MOTORON_MAX_ACCELERATION,
    MOTORON_MAX_DECELERATION,
    RIGHT_MOTOR_CHANNEL,
    WHEEL_ENCODERS,
)
from payload_drivetrain.wheel_encoder import open_wheel_encoders


class DrivetrainNode(Node):
    """Command the Motorons and optionally read the four wheel encoders."""

    def __init__(self) -> None:
        """Set up joystick control and optional wheel encoder feedback."""
        super().__init__("drivetrain")

        self._throttle_axis = self.declare_parameter("throttle_axis", DEFAULT_THROTTLE_AXIS).value

        self._turn_axis = self.declare_parameter("turn_axis", DEFAULT_TURN_AXIS).value

        self._deadband = self.declare_parameter("deadband", DEFAULT_DEADBAND).value

        self._max_speed = self.declare_parameter("max_speed", DEFAULT_MAX_SPEED).value

        # Initialize front and back motor controllers
        self._front_mc = motoron.MotoronI2C(
            bus=FRONT_MOTORON_BUS,
            address=MOTORON_I2C_ADDRESS,
        )

        self._back_mc = motoron.MotoronI2C(
            bus=BACK_MOTORON_BUS,
            address=MOTORON_I2C_ADDRESS,
        )

        # Initialize both controllers
        for mc in (self._front_mc, self._back_mc):
            mc.reinitialize()
            mc.disable_crc()
            mc.clear_reset_flag()

            mc.set_max_acceleration(LEFT_MOTOR_CHANNEL, MOTORON_MAX_ACCELERATION)
            mc.set_max_deceleration(LEFT_MOTOR_CHANNEL, MOTORON_MAX_DECELERATION)

        self._last_joy_time = None

        self.create_subscription(
            Joy,
            "joy",
            self._on_joy,
            10,
        )

        self.create_timer(
            JOY_WATCHDOG_PERIOD_SEC,
            self._check_joy_timeout,
        )

        self.get_logger().info(
            "Drivetrain initialized: "
            f"Front bus={FRONT_MOTORON_BUS}, "
            f"Back bus={BACK_MOTORON_BUS}"
        )

        self._encoder_buses = ExitStack()
        try:
            self._start_encoders()
        except BaseException:
            self.destroy_node()
            raise

    def _start_encoders(self) -> None:
        enabled = self.declare_parameter(
            "enable_encoders", False, descriptor=ParameterDescriptor(read_only=True)
        ).value
        poll_rate = self.declare_parameter(
            "poll_rate_hz",
            DEFAULT_ENCODER_POLL_RATE_HZ,
            descriptor=ParameterDescriptor(read_only=True),
        ).value
        if not enabled:
            return

        try:
            if not isfinite(poll_rate) or poll_rate <= 0:
                raise ValueError("poll_rate_hz must be finite and positive")
            self._wheels = open_wheel_encoders(WHEEL_ENCODERS, self._encoder_buses)
        except (ImportError, OSError, RuntimeError, ValueError) as error:
            self._encoder_buses.close()
            self.get_logger().error(f"Wheel encoder feedback disabled: {error}")
            return

        self._last_sample_ns: int | None = None
        self._joint_state_publisher = self.create_publisher(JointState, "joint_states", 10)
        # Allow the joystick and watchdog callbacks to run during encoder reads.
        self._encoder_callback_group = MutuallyExclusiveCallbackGroup()
        self.create_timer(
            1.0 / poll_rate, self._poll_encoders, callback_group=self._encoder_callback_group
        )

    def _poll_encoders(self) -> None:
        start_ns = monotonic_ns()
        raw_counts = []
        for config, wheel in zip(WHEEL_ENCODERS, self._wheels, strict=True):
            try:
                raw_counts.append(wheel.counter.read_count_raw())
            except OSError as error:
                self.get_logger().warning(
                    f"Read failed for {config.joint_name} on /dev/i2c-{config.bus} "
                    f"at {config.address:#04x}: {error}",
                    throttle_duration_sec=ENCODER_WARNING_THROTTLE_SEC,
                )
                return

        # Use the midpoint of the poll for the physical interval between samples.
        sample_ns = (start_ns + monotonic_ns()) // 2
        elapsed_sec = (
            (sample_ns - self._last_sample_ns) / 1e9 if self._last_sample_ns is not None else None
        )
        self._last_sample_ns = sample_ns

        msg = JointState()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.name = [config.joint_name for config in WHEEL_ENCODERS]
        for wheel, raw_count in zip(self._wheels, raw_counts, strict=True):
            position, velocity = wheel.sample(raw_count, elapsed_sec)
            msg.position.append(position)
            if velocity is not None:
                msg.velocity.append(velocity)
        self._joint_state_publisher.publish(msg)

    def _on_joy(self, msg: Joy) -> None:
        if max(self._throttle_axis, self._turn_axis) >= len(msg.axes):
            self.get_logger().warn(
                "Joy message has too few axes",
                throttle_duration_sec=5.0,
            )
            return

        self._last_joy_time = self.get_clock().now()

        throttle = self._apply_deadband(msg.axes[self._throttle_axis])

        turn = self._apply_deadband(msg.axes[self._turn_axis])

        left, right = arcade_drive(throttle, turn)

        self._set_motor_outputs(left, right)

    def _apply_deadband(self, value: float) -> float:
        return 0.0 if abs(value) < self._deadband else value

    def _apply_inversion(self, speed: int, invert: bool) -> int:
        return -speed if invert else speed

    def _set_motor_outputs(self, left: float, right: float) -> None:
        # Convert joystick outputs to Motoron speed values
        left_speed = round(left * self._max_speed)
        right_speed = round(right * self._max_speed)

        # Apply individual motor inversions
        front_left = self._apply_inversion(left_speed, INVERT_FRONT_LEFT)

        front_right = self._apply_inversion(right_speed, INVERT_FRONT_RIGHT)

        back_left = self._apply_inversion(left_speed, INVERT_BACK_LEFT)

        back_right = self._apply_inversion(right_speed, INVERT_BACK_RIGHT)

        # Front motor controller
        # Motor 1 = Left
        # Motor 2 = Right
        self._front_mc.set_speed(LEFT_MOTOR_CHANNEL, front_left)
        self._front_mc.set_speed(RIGHT_MOTOR_CHANNEL, front_right)

        # Back motor controller
        # Motor 1 = Left
        # Motor 2 = Right
        self._back_mc.set_speed(LEFT_MOTOR_CHANNEL, back_left)
        self._back_mc.set_speed(RIGHT_MOTOR_CHANNEL, back_right)

        self.get_logger().debug(
            f"Front: L={front_left} R={front_right} | " f"Back: L={back_left} R={back_right}"
        )

    def _check_joy_timeout(self) -> None:
        if self._last_joy_time is None:
            return

        elapsed = (self.get_clock().now() - self._last_joy_time).nanoseconds / 1e9

        if elapsed > JOY_TIMEOUT_SEC:
            self._set_motor_outputs(0.0, 0.0)

            self._last_joy_time = None

            self.get_logger().warn("Joystick timeout: stopping motors.")

    def destroy_node(self):
        """Stop the motors and release the encoder buses and ROS entities."""
        try:
            self._set_motor_outputs(0.0, 0.0)
        finally:
            try:
                self._encoder_buses.close()
            finally:
                super().destroy_node()


def main(args=None) -> None:
    """Run the drivetrain node until ROS shuts down."""
    try:
        with ExitStack() as resources:
            rclpy.init(args=args)
            resources.callback(rclpy.try_shutdown)
            node = DrivetrainNode()
            resources.callback(node.destroy_node)
            executor = MultiThreadedExecutor(num_threads=2)
            resources.callback(executor.shutdown)
            executor.add_node(node)
            executor.spin()
    except (KeyboardInterrupt, ExternalShutdownException):
        pass


if __name__ == "__main__":
    main()
