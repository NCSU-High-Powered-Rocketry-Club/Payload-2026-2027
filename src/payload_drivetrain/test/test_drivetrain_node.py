from dataclasses import replace
from math import pi, tau
from unittest.mock import MagicMock, Mock, patch

import pytest

from payload_drivetrain import constants, wheel_encoder
from payload_drivetrain.drivers.ls7866c import LS7866C

rclpy = pytest.importorskip("rclpy")
drivetrain_node = pytest.importorskip("payload_drivetrain.drivetrain_node")


@pytest.fixture
def hardware(monkeypatch):
    """Mock both motor controllers and the encoder buses for a ROS node.

    Args:
        monkeypatch: Fixture for replacing hardware and settings.

    Yields:
        Mock I²C connections for the front and back wheels.
    """
    # Exercise address reuse across two independent buses.
    for name, bus, address in (
        ("FRONT_LEFT_ENCODER", 3, 0x70),
        ("FRONT_RIGHT_ENCODER", 3, 0x71),
        ("BACK_LEFT_ENCODER", 1, 0x70),
        ("BACK_RIGHT_ENCODER", 1, 0x71),
    ):
        config = replace(
            getattr(constants, name), bus=bus, address=address, counts_per_wheel_revolution=400
        )
        monkeypatch.setattr(constants, name, config)
    buses = (MagicMock(), MagicMock())
    monkeypatch.setattr(constants, "ENABLE_ENCODERS", True)
    monkeypatch.setattr(drivetrain_node.motoron, "MotoronI2C", Mock(side_effect=[Mock(), Mock()]))
    monkeypatch.setattr(wheel_encoder, "SMBus", Mock(side_effect=buses))
    monkeypatch.setattr(LS7866C, "configure", Mock(return_value=True))
    rclpy.init()
    yield buses
    rclpy.try_shutdown()


@pytest.fixture
def make_node(hardware, request):
    """Provide a factory that registers node cleanup with pytest.

    Args:
        hardware: Fixture that sets up mocked hardware and ROS.
        request: Pytest fixture request used to register cleanup.

    Returns:
        A callable that constructs a drivetrain node.
    """

    def create():
        """Create a node using the test hardware.

        Returns:
            A drivetrain node that pytest will destroy during teardown.
        """
        node = drivetrain_node.DrivetrainNode()
        request.addfinalizer(node.destroy_node)
        return node

    return create


def test_joystick_uses_drivetrain_constants(monkeypatch, make_node):
    """Check that joystick commands use the configured axes, deadband, and speed.

    Args:
        monkeypatch: Fixture for replacing settings.
        make_node: Factory for drivetrain nodes with mocked hardware.
    """
    monkeypatch.setattr(constants, "THROTTLE_AXIS", 0)
    monkeypatch.setattr(constants, "TURN_AXIS", 1)
    monkeypatch.setattr(constants, "DEADBAND", 0.15)
    monkeypatch.setattr(constants, "MAX_SPEED", 400)
    node = make_node()

    node._on_joy(Mock(axes=[0.5, 0.1]))
    node._front_mc.set_speed.assert_any_call(constants.LEFT_MOTOR_CHANNEL, 200)

    node._on_joy(Mock(axes=[0.5, 0.25]))
    node._front_mc.set_speed.assert_any_call(constants.LEFT_MOTOR_CHANNEL, 100)


def test_encoder_timer_uses_poll_rate(monkeypatch, make_node):
    """Check that the feedback timer uses the configured polling rate.

    Args:
        monkeypatch: Fixture for replacing settings.
        make_node: Factory for drivetrain nodes with mocked hardware.
    """
    monkeypatch.setattr(constants, "ENCODER_POLL_RATE_HZ", 50.0)
    with patch.object(drivetrain_node.DrivetrainNode, "create_timer") as timer:
        node = make_node()

    timer.assert_any_call(0.02, node._poll_encoders, callback_group=node._encoder_callback_group)


def test_four_independent_encoders_and_shared_buses(hardware, make_node):
    """Check bus sharing, wheel order, and recovery from a missed read.

    Args:
        hardware: Mock I²C connections for the front and back wheels.
        make_node: Factory for drivetrain nodes with mocked hardware.
    """
    node = make_node()
    front, back = hardware
    front.__enter__.return_value.open.assert_called_once_with(3)
    back.__enter__.return_value.open.assert_called_once_with(1)
    assert node._front_left_encoder.joint_name == "front_left_wheel_joint"
    assert node._front_right_encoder.joint_name == "front_right_wheel_joint"
    assert node._back_left_encoder.joint_name == "back_left_wheel_joint"
    assert node._back_right_encoder.joint_name == "back_right_wheel_joint"
    assert LS7866C.configure.call_count == 4

    publisher = Mock()
    node._joint_state_publisher = publisher

    # The third wheel misses a read while the other three keep sampling.
    reads = [10, 20, 30, 40, 210, 120, OSError("NACK"), 40, 410, 220, 130, 2**32 - 60]
    times = [0] * 8 + [0.5] * 7 + [1] * 8
    with (
        patch.object(LS7866C, "read_count_raw", side_effect=reads),
        patch.object(wheel_encoder, "monotonic", side_effect=times),
    ):
        node._poll_encoders()
        first = publisher.publish.call_args.args[0]
        assert first.name == [
            "front_left_wheel_joint",
            "front_right_wheel_joint",
            "back_left_wheel_joint",
            "back_right_wheel_joint",
        ]
        assert list(first.position) == [0.0] * 4
        assert not first.velocity

        node._poll_encoders()
        assert publisher.publish.call_count == 1

        node._poll_encoders()
        assert publisher.publish.call_count == 2
        last = publisher.publish.call_args.args[0]
        assert list(last.position) == pytest.approx([tau, pi, pi / 2, -pi / 2])
        assert list(last.velocity) == pytest.approx([tau, pi, pi / 2, -pi])


def test_first_complete_publish_omits_partial_velocities(make_node):
    """Check that a wheel's missed first read keeps the velocity array empty.

    Args:
        make_node: Factory for drivetrain nodes with mocked hardware.
    """
    node = make_node()
    node._joint_state_publisher = Mock()
    with (
        patch.object(LS7866C, "read_count_raw", side_effect=[0, 0, OSError("NACK"), 0, 1, 1, 1, 1]),
        patch.object(wheel_encoder, "monotonic", side_effect=[0] * 7 + [1] * 8),
    ):
        node._poll_encoders()
        node._poll_encoders()

    node._joint_state_publisher.publish.assert_called_once()
    msg = node._joint_state_publisher.publish.call_args.args[0]
    assert len(msg.position) == 4
    assert not msg.velocity


def test_register_mismatch_disables_feedback(hardware, make_node):
    """Check that a configuration mismatch disables feedback and closes the bus.

    Args:
        hardware: Mock I²C connections for the front and back wheels.
        make_node: Factory for drivetrain nodes with mocked hardware.
    """
    LS7866C.configure.return_value = False
    node = make_node()
    assert node._joint_state_publisher is None
    hardware[0].__exit__.assert_called_once()


def test_disabled_feedback_leaves_buses_closed(monkeypatch, make_node):
    """Check that disabled feedback leaves the encoder buses closed.

    Args:
        monkeypatch: Fixture for replacing settings.
        make_node: Factory for drivetrain nodes with mocked hardware.
    """
    monkeypatch.setattr(constants, "ENABLE_ENCODERS", False)
    node = make_node()
    assert node._joint_state_publisher is None
    wheel_encoder.SMBus.assert_not_called()


def test_missing_i2c_support_leaves_feedback_disabled(monkeypatch, make_node):
    """Check that a missing I²C library leaves feedback disabled.

    Args:
        monkeypatch: Fixture for replacing hardware interfaces.
        make_node: Factory for drivetrain nodes with mocked hardware.
    """
    monkeypatch.setattr(wheel_encoder, "SMBus", None)
    node = make_node()
    assert node._joint_state_publisher is None


def test_shutdown_closes_each_shared_bus_once(hardware):
    """Check that node shutdown closes each shared encoder connection once.

    Args:
        hardware: Mock I²C connections for the front and back wheels.
    """
    node = drivetrain_node.DrivetrainNode()
    node.destroy_node()
    for bus in hardware:
        bus.__exit__.assert_called_once()


def test_configuration_failure_closes_all_buses_and_keeps_drive_available(hardware, make_node):
    """Check that encoder setup errors release the buses and preserve motor control.

    Args:
        hardware: Mock I²C connections for the front and back wheels.
        make_node: Factory for drivetrain nodes with mocked hardware.
    """
    LS7866C.configure.side_effect = [True, True, OSError("NACK"), True]
    node = make_node()
    assert node._joint_state_publisher is None
    for bus in hardware:
        bus.__exit__.assert_called_once()
    node._set_motor_outputs(0.5, 0.5)
    node._front_mc.set_speed.assert_called()
    node._back_mc.set_speed.assert_called()
