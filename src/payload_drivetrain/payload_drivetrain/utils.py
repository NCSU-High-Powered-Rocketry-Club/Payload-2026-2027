"""Joystick and motor calculations for the drivetrain."""


def deadband(value: float, threshold: float) -> float:
    """Ignore joystick movement below the threshold in either direction."""
    return 0.0 if abs(value) < threshold else value


def invert(speed: int, inverted: bool) -> int:
    """Reverse the speed for a motor mounted in the opposite direction."""
    return -speed if inverted else speed


def arcade_drive(throttle: float, turn: float) -> tuple[float, float]:
    """Convert throttle/turn inputs in [-1, 1] to (left, right) outputs in [-1, 1].

    Outputs are scaled down together when either side would exceed 1 so the
    turn ratio is preserved.
    """
    left = throttle - turn
    right = throttle + turn
    largest = max(abs(left), abs(right), 1.0)
    return left / largest, right / largest
