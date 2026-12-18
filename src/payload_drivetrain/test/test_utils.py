import pytest

from payload_drivetrain.utils import arcade_drive, deadband, invert


@pytest.mark.parametrize("value", [-0.04, 0.0, 0.04])
def test_deadband_ignores_small_inputs(value):
    """Check that small stick movements are suppressed.

    Args:
        value: Joystick input inside the deadband.
    """
    assert deadband(value, 0.05) == 0.0


@pytest.mark.parametrize("value", [-1.0, -0.05, 0.05, 1.0])
def test_deadband_preserves_inputs_at_or_above_threshold(value):
    """Check that stick movement at the threshold or above is preserved.

    Args:
        value: Joystick input at or outside the deadband.
    """
    assert deadband(value, 0.05) == value


@pytest.mark.parametrize("speed", [-400, 0, 400])
def test_invert(speed):
    """Check motor commands with and without the inversion flag.

    Args:
        speed: Signed motor speed to test.
    """
    assert invert(speed, True) == -speed
    assert invert(speed, False) == speed


def test_forward():
    """Check that forward input drives both sides at equal speed."""
    assert arcade_drive(0.5, 0.0) == (0.5, 0.5)


def test_spin_in_place():
    """Check that turning in place drives the sides in opposite directions."""
    assert arcade_drive(0.0, 1.0) == (-1.0, 1.0)


def test_saturation_preserves_ratio():
    """Check that limiting the maximum output preserves the drive ratio."""
    left, right = arcade_drive(1.0, 1.0)
    assert (left, right) == pytest.approx((0.0, 1.0))
