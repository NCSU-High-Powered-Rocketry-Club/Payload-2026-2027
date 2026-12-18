from contextlib import ExitStack
from math import pi, tau
from unittest.mock import MagicMock, Mock, patch

import pytest

from payload_drivetrain import wheel_encoder
from payload_drivetrain.constants import WheelEncoderConfig
from payload_drivetrain.drivers.ls7866c import LS7866C
from payload_drivetrain.wheel_encoder import WheelEncoder


@pytest.fixture
def make_encoder(monkeypatch):
    """Set up a factory whose encoders share mocked I²C connections.

    Args:
        monkeypatch: Fixture for replacing hardware interfaces.

    Yields:
        A factory that creates encoders using the shared connections.
    """
    monkeypatch.setattr(wheel_encoder, "SMBus", MagicMock())
    monkeypatch.setattr(LS7866C, "configure", Mock(return_value=True))
    buses = {}
    with ExitStack() as bus_resources:

        def create(config):
            """Create a wheel encoder for a test.

            Args:
                config: Wiring and calibration for the simulated wheel.

            Returns:
                A wheel encoder using a mocked bus connection.
            """
            return WheelEncoder(config, buses, bus_resources)

        yield create


def test_poll_updates_both_getters_without_extra_reads(make_encoder):
    """Check that one read updates both cached measurements.

    Args:
        make_encoder: Factory for encoders with mocked hardware.
    """
    wheel = make_encoder(WheelEncoderConfig("wheel", 1, 0x70, 400))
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
def test_rollover_and_encoder_direction(make_encoder, first, second, direction, expected_sign):
    """Check the angle and velocity across rollover in either direction.

    Args:
        make_encoder: Factory for encoders with mocked hardware.
        first: First raw count.
        second: Raw count after rollover.
        direction: Configured direction multiplier.
        expected_sign: Expected sign of the measured movement.
    """
    wheel = make_encoder(WheelEncoderConfig("wheel", 1, 0x70, 8, direction))
    with (
        patch.object(LS7866C, "read_count_raw", side_effect=[first, second]),
        patch.object(wheel_encoder, "monotonic", side_effect=[0, 0, 0.25, 0.25]),
    ):
        wheel.poll()
        wheel.poll()

    assert wheel.get_position() == pytest.approx(expected_sign * pi)
    assert wheel.get_velocity() == pytest.approx(expected_sign * 4 * pi)


def test_counter_reports_register_mismatch():
    """Check that configuration reports a register readback mismatch."""
    counter = LS7866C(Mock())
    with (
        patch.object(counter, "write_register"),
        patch.object(counter, "read_register", return_value=b"\x00"),
    ):
        assert not counter.configure()


def test_failed_poll_preserves_previous_sample(make_encoder):
    """Check that a failed read preserves the wheel's count and timestamp.

    Args:
        make_encoder: Factory for encoders with mocked hardware.
    """
    wheel = make_encoder(WheelEncoderConfig("wheel", 1, 0x70, 400))
    with (
        patch.object(LS7866C, "read_count_raw", side_effect=[100, OSError(), 500]),
        patch.object(wheel_encoder, "monotonic", side_effect=[0, 0, 0.25, 0.5, 0.5]),
    ):
        assert wheel.poll()
        assert not wheel.poll()
        assert wheel.get_position() == 0.0
        assert wheel.get_velocity() is None
        assert wheel.poll()

    assert wheel.get_position() == pytest.approx(tau)
    assert wheel.get_velocity() == pytest.approx(2 * tau)


def test_encoders_reuse_bus_and_release_it_once(monkeypatch):
    """Check that two wheels on one bus share its connection and cleanup.

    Args:
        monkeypatch: Fixture for replacing hardware interfaces.
    """
    bus = MagicMock()
    monkeypatch.setattr(wheel_encoder, "SMBus", Mock(return_value=bus))
    monkeypatch.setattr(LS7866C, "configure", Mock(return_value=True))
    buses = {}
    with ExitStack() as bus_resources:
        WheelEncoder(WheelEncoderConfig("left", 1, 0x70, 400), buses, bus_resources)
        WheelEncoder(WheelEncoderConfig("right", 1, 0x71, 400), buses, bus_resources)
        bus.__enter__.return_value.open.assert_called_once_with(1)
        bus.__exit__.assert_not_called()

    bus.__exit__.assert_called_once()
