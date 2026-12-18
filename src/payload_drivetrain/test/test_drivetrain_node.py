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
    monkeypatch.setattr(constants, "DEFAULT_ENABLE_ENCODERS", True)
    monkeypatch.setattr(drivetrain_node.motoron, "MotoronI2C", Mock(side_effect=[Mock(), Mock()]))
    monkeypatch.setattr(wheel_encoder, "SMBus", Mock(side_effect=buses))
    monkeypatch.setattr(LS7866C, "configure", Mock(return_value=True))
    rclpy.init()
    yield buses
    rclpy.try_shutdown()


@pytest.fixture
def make_node(hardware, request):
    def create():
        node = drivetrain_node.DrivetrainNode()
        request.addfinalizer(node.destroy_node)
        return node

    return create


def test_four_independent_encoders_and_shared_buses(hardware, make_node):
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

    # The third wheel fails during the middle poll. No wheel should advance.
    reads = [10, 20, 30, 40, 300, 200, OSError("NACK"), 410, 220, 30, 2**32 - 60]
    times = [0, 0, 0.5, 1, 1]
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
        assert list(last.position) == pytest.approx([tau, pi, 0.0, -pi / 2])
        assert list(last.velocity) == pytest.approx([tau, pi, 0.0, -pi / 2])


def test_register_mismatch_disables_feedback(hardware, make_node):
    LS7866C.configure.return_value = False
    node = make_node()
    assert node._joint_state_publisher is None
    hardware[0].__exit__.assert_called_once()


def test_disabled_feedback_leaves_buses_closed(monkeypatch, make_node):
    monkeypatch.setattr(constants, "DEFAULT_ENABLE_ENCODERS", False)
    node = make_node()
    assert node._joint_state_publisher is None
    wheel_encoder.SMBus.assert_not_called()


def test_missing_i2c_support_leaves_feedback_disabled(monkeypatch, make_node):
    monkeypatch.setattr(wheel_encoder, "SMBus", None)
    node = make_node()
    assert node._joint_state_publisher is None


def test_shutdown_closes_each_shared_bus_once(hardware):
    node = drivetrain_node.DrivetrainNode()
    node.destroy_node()
    for bus in hardware:
        bus.__exit__.assert_called_once()


def test_configuration_failure_closes_all_buses_and_keeps_drive_available(hardware, make_node):
    LS7866C.configure.side_effect = [True, True, OSError("NACK"), True]
    node = make_node()
    assert node._joint_state_publisher is None
    for bus in hardware:
        bus.__exit__.assert_called_once()
    node._set_motor_outputs(0.5, 0.5)
    node._front_mc.set_speed.assert_called()
    node._back_mc.set_speed.assert_called()
