from math import pi, tau
from unittest.mock import MagicMock, Mock, patch

import pytest

from payload_drivetrain import wheel_encoder
from payload_drivetrain.constants import WheelEncoderConfig
from payload_drivetrain.drivers.ls7866c import LS7866C
from payload_drivetrain.wheel_encoder import EncoderBuses, WheelEncoder


@pytest.fixture
def buses(monkeypatch):
    monkeypatch.setattr(wheel_encoder, "SMBus", MagicMock())
    monkeypatch.setattr(LS7866C, "configure", Mock(return_value=True))
    connections = EncoderBuses()
    yield connections
    connections.close()


def test_poll_updates_both_getters_without_extra_reads(buses):
    wheel = WheelEncoder(WheelEncoderConfig("wheel", 1, 0x70, 400), buses)
    with (
        patch.object(LS7866C, "read_count_raw", side_effect=[1234, 1634, 1634]) as read,
        patch.object(wheel_encoder, "monotonic", side_effect=[0, 0, 0.5, 0.5, 0.6, 0.6]),
    ):
        assert wheel.poll()
        assert wheel.get_position() == 0.0
        assert wheel.get_velocity() is None

        assert wheel.poll()
        assert wheel.get_position() == pytest.approx(tau)
        assert wheel.get_velocity() == pytest.approx(2 * tau)

        assert wheel.poll()
        assert wheel.get_position() == pytest.approx(tau)
        assert wheel.get_velocity() == 0.0
        assert read.call_count == 3


@pytest.mark.parametrize(
    ("first", "second", "direction", "expected_sign"),
    [
        (2**32 - 2, 2, 1, 1),
        (2, 2**32 - 2, 1, -1),
        (2**32 - 2, 2, -1, -1),
    ],
)
def test_rollover_and_encoder_direction(buses, first, second, direction, expected_sign):
    wheel = WheelEncoder(WheelEncoderConfig("wheel", 1, 0x70, 8, direction), buses)
    with (
        patch.object(LS7866C, "read_count_raw", side_effect=[first, second]),
        patch.object(wheel_encoder, "monotonic", side_effect=[0, 0, 0.25, 0.25]),
    ):
        wheel.poll()
        wheel.poll()

    assert wheel.get_position() == pytest.approx(expected_sign * pi)
    assert wheel.get_velocity() == pytest.approx(expected_sign * 4 * pi)


def test_counter_reports_register_mismatch():
    counter = LS7866C(Mock())
    with (
        patch.object(counter, "write_register"),
        patch.object(counter, "read_register", return_value=b"\x00"),
    ):
        assert not counter.configure()


def test_failed_group_poll_preserves_previous_sample(buses):
    left = WheelEncoder(WheelEncoderConfig("left", 1, 0x70, 400), buses)
    right = WheelEncoder(WheelEncoderConfig("right", 1, 0x71, 200, -1), buses)
    wheels = (left, right)
    with (
        patch.object(LS7866C, "read_count_raw", side_effect=[100, 800, 200, OSError(), 500, 700]),
        patch.object(wheel_encoder, "monotonic", side_effect=[0, 0, 0.25, 0.5, 0.5]),
    ):
        assert WheelEncoder.poll_all(wheels)
        assert not WheelEncoder.poll_all(wheels)
        assert left.get_position() == 0.0
        assert right.get_velocity() is None
        assert WheelEncoder.poll_all(wheels)

    assert left.get_position() == pytest.approx(tau)
    assert left.get_velocity() == pytest.approx(2 * tau)
    assert right.get_position() == pytest.approx(pi)
    assert right.get_velocity() == pytest.approx(tau)
