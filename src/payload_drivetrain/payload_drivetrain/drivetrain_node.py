"""Drive the rover from joystick commands and publish wheel encoder feedback."""

from contextlib import ExitStack

import motoron
import rclpy
from rclpy.callback_groups import MutuallyExclusiveCallbackGroup
from rclpy.executors import ExternalShutdownException, MultiThreadedExecutor
from rclpy.node import Node
from sensor_msgs.msg import JointState, Joy

from payload_drivetrain import constants
from payload_drivetrain.drivers import SMBus
from payload_drivetrain.utils import arcade_drive, deadband, invert
from payload_drivetrain.wheel_encoder import WheelEncoder


class DrivetrainNode(Node):
    """Command the Motorons and optionally read one encoder per motor."""

    def __init__(self) -> None:
        """Set up joystick control and optional wheel encoder feedback."""
        super().__init__("drivetrain")
        self._last_joy_time = None

        self._front_mc = motoron.MotoronI2C(
            bus=constants.FRONT_MOTORON_BUS, address=constants.MOTORON_I2C_ADDRESS
        )
        self._back_mc = motoron.MotoronI2C(
            bus=constants.BACK_MOTORON_BUS, address=constants.MOTORON_I2C_ADDRESS
        )
        self._encoder_buses: dict[int, SMBus] = {}
        self._encoder_resources = ExitStack()
        self._joint_state_publisher = None

        # Release hardware if startup fails before the executor takes ownership.
        with ExitStack() as startup:
            startup.callback(self.destroy_node)
            for controller in (self._front_mc, self._back_mc):
                controller.reinitialize()
                controller.disable_crc()
                controller.clear_reset_flag()
                controller.set_max_acceleration(
                    constants.LEFT_MOTOR_CHANNEL, constants.MOTORON_MAX_ACCELERATION
                )
                controller.set_max_deceleration(
                    constants.LEFT_MOTOR_CHANNEL, constants.MOTORON_MAX_DECELERATION
                )

            self.create_subscription(Joy, "joy", self._on_joy, constants.TOPIC_QUEUE_DEPTH)
            self.create_timer(constants.JOY_WATCHDOG_PERIOD_SEC, self._check_joy_timeout)
            if constants.ENABLE_ENCODERS:
                self._start_encoders()
            startup.pop_all()

        self.get_logger().info(
            f"Drivetrain initialized: front bus={constants.FRONT_MOTORON_BUS}, "
            f"back bus={constants.BACK_MOTORON_BUS}"
        )

    def _start_encoders(self) -> None:
        """Configure the four encoders and schedule their feedback."""
        self._encoder_resources.callback(self._encoder_buses.clear)
        self._front_left_encoder = WheelEncoder(
            constants.FRONT_LEFT_ENCODER, self._encoder_buses, self._encoder_resources
        )
        self._front_right_encoder = WheelEncoder(
            constants.FRONT_RIGHT_ENCODER, self._encoder_buses, self._encoder_resources
        )
        self._back_left_encoder = WheelEncoder(
            constants.BACK_LEFT_ENCODER, self._encoder_buses, self._encoder_resources
        )
        self._back_right_encoder = WheelEncoder(
            constants.BACK_RIGHT_ENCODER, self._encoder_buses, self._encoder_resources
        )

        startup_error = (
            self._front_left_encoder.startup_error
            or self._front_right_encoder.startup_error
            or self._back_left_encoder.startup_error
            or self._back_right_encoder.startup_error
        )
        if startup_error:
            self.get_logger().error(startup_error)
            self._encoder_resources.close()
            return

        self._joint_state_publisher = self.create_publisher(
            JointState, "joint_states", constants.TOPIC_QUEUE_DEPTH
        )
        # Let the watchdog and joystick run while the encoders wait on I2C.
        self._encoder_callback_group = MutuallyExclusiveCallbackGroup()
        self.create_timer(
            1.0 / constants.ENCODER_POLL_RATE_HZ,
            self._poll_encoders,
            callback_group=self._encoder_callback_group,
        )

    def _poll_encoders(self) -> None:
        """Poll each wheel and publish feedback when all four reads succeed."""
        encoders = (
            self._front_left_encoder,
            self._front_right_encoder,
            self._back_left_encoder,
            self._back_right_encoder,
        )
        # Attempt every read so one failed wheel does not delay another wheel's sample.
        poll_results = [encoder.poll() for encoder in encoders]
        if not all(poll_results):
            self.get_logger().warning(
                "Encoder read failed. Skipping this sample.",
                throttle_duration_sec=constants.WARNING_THROTTLE_SEC,
            )
            return

        msg = JointState()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.name = [encoder.joint_name for encoder in encoders]
        msg.position = [encoder.get_position() for encoder in encoders]
        velocities = [encoder.get_velocity() for encoder in encoders]
        # JointState requires an empty velocity array or one entry per joint.
        if None not in velocities:
            msg.velocity = velocities
        self._joint_state_publisher.publish(msg)

    def _on_joy(self, msg: Joy) -> None:
        """Convert joystick input into commands for both motor controllers.

        Args:
            msg: Joystick message containing the throttle and turn axes.
        """
        if max(constants.THROTTLE_AXIS, constants.TURN_AXIS) >= len(msg.axes):
            self.get_logger().warning(
                "Joy message has too few axes",
                throttle_duration_sec=constants.WARNING_THROTTLE_SEC,
            )
            return

        self._last_joy_time = self.get_clock().now()
        throttle = deadband(msg.axes[constants.THROTTLE_AXIS], constants.DEADBAND)
        turn = deadband(msg.axes[constants.TURN_AXIS], constants.DEADBAND)
        left, right = arcade_drive(throttle, turn)
        self._set_motor_outputs(left, right)

    def _set_motor_outputs(self, left: float, right: float) -> None:
        """Scale and send a drive command to all four motors.

        Args:
            left: Normalized left-side command from -1 to 1.
            right: Normalized right-side command from -1 to 1.
        """
        left_speed = round(left * constants.MAX_SPEED)
        right_speed = round(right * constants.MAX_SPEED)
        front_left = invert(left_speed, constants.INVERT_FRONT_LEFT)
        front_right = invert(right_speed, constants.INVERT_FRONT_RIGHT)
        back_left = invert(left_speed, constants.INVERT_BACK_LEFT)
        back_right = invert(right_speed, constants.INVERT_BACK_RIGHT)

        self._front_mc.set_speed(constants.LEFT_MOTOR_CHANNEL, front_left)
        self._front_mc.set_speed(constants.RIGHT_MOTOR_CHANNEL, front_right)
        self._back_mc.set_speed(constants.LEFT_MOTOR_CHANNEL, back_left)
        self._back_mc.set_speed(constants.RIGHT_MOTOR_CHANNEL, back_right)

        self.get_logger().debug(
            f"Front: L={front_left} R={front_right} | Back: L={back_left} R={back_right}"
        )

    def _check_joy_timeout(self) -> None:
        """Stop the motors when joystick messages stop arriving."""
        if self._last_joy_time is None:
            return

        elapsed = (self.get_clock().now() - self._last_joy_time).nanoseconds
        if elapsed > constants.JOY_TIMEOUT_SEC * constants.NANOSECONDS_PER_SECOND:
            self._set_motor_outputs(0.0, 0.0)
            self._last_joy_time = None
            self.get_logger().warning("Joystick timeout: stopping motors.")

    def destroy_node(self) -> None:
        """Stop the motors and release the encoder buses and ROS entities."""
        with ExitStack() as cleanup:
            cleanup.callback(super().destroy_node)
            cleanup.callback(self._encoder_resources.close)
            self._set_motor_outputs(0.0, 0.0)


def main() -> None:
    """Run the drivetrain node until ROS shuts down."""
    try:
        with ExitStack() as resources:
            rclpy.init()
            resources.callback(rclpy.try_shutdown)
            node = DrivetrainNode()
            resources.callback(node.destroy_node)
            executor = MultiThreadedExecutor(num_threads=constants.EXECUTOR_THREADS)
            resources.callback(executor.shutdown)
            executor.add_node(node)
            executor.spin()
    except (KeyboardInterrupt, ExternalShutdownException):
        pass


if __name__ == "__main__":
    main()
