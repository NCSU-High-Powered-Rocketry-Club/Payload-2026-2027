from math import pi, tau

import pytest

from payload_drivetrain.drivers.ls7866c import LS7866C
from payload_drivetrain.wheel_encoder import WheelEncoder


def test_first_sample_sets_position_origin_without_velocity():
    wheel = WheelEncoder(LS7866C(object()), counts_per_wheel_revolution=400, direction=1)

    assert wheel.sample(1234, None) == (0.0, None)
    assert wheel.sample(1634, 0.5) == pytest.approx((tau, 2 * tau))
    assert wheel.sample(1634, 0.1) == pytest.approx((tau, 0.0))


@pytest.mark.parametrize(
    ("first", "second", "direction", "expected_sign"),
    [
        (2**32 - 2, 2, 1, 1),
        (2, 2**32 - 2, 1, -1),
        (2**32 - 2, 2, -1, -1),
    ],
)
def test_rollover_and_encoder_direction(first, second, direction, expected_sign):
    wheel = WheelEncoder(LS7866C(object()), counts_per_wheel_revolution=8, direction=direction)

    wheel.sample(first, None)
    assert wheel.sample(second, 0.25) == pytest.approx((expected_sign * pi, expected_sign * 4 * pi))
