"""Joystick and motor calculations for the drivetrain."""


def deadband(value: float, threshold: float) -> float:
    """Ignore small joystick movements in either direction.

    Args:
        value: Joystick axis value.
        threshold: Minimum absolute value to keep.

    Returns:
        Zero below the threshold, or the original value otherwise.
    """
    return 0.0 if abs(value) < threshold else value


def invert(speed: int, inverted: bool) -> int:
    """Apply the motor's mounting direction to its speed.

    Args:
        speed: Signed motor speed.
        inverted: Whether to reverse the command.

    Returns:
        The motor speed with the requested direction applied.
    """
    return -speed if inverted else speed


def arcade_drive(throttle: float, turn: float) -> tuple[float, float]:
    """Mix throttle and turn into left and right drive commands.

    Args:
        throttle: Forward or reverse input from -1 to 1.
        turn: Steering input from -1 to 1.

    Returns:
        Left and right commands from -1 to 1, scaled together to preserve their ratio.
    """
    left = throttle - turn
    right = throttle + turn
    largest = max(abs(left), abs(right), 1.0)
    return left / largest, right / largest
