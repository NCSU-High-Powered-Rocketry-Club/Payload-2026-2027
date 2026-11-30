"""Convert encoder counts into continuous wheel position and velocity."""

from __future__ import annotations

from math import isfinite, tau
from typing import TYPE_CHECKING

from payload_drivetrain.constants import ENCODER_COUNTER_BITS, ENCODER_QUADRATURE_MODE
from payload_drivetrain.drivers.ls7866c import LS7866C

if TYPE_CHECKING:
    from contextlib import ExitStack

    from payload_drivetrain.constants import WheelEncoderConfig


class WheelEncoder:
    """Track one wheel's motion from successive counter samples."""

    def __init__(
        self, counter: LS7866C, counts_per_wheel_revolution: float, direction: int
    ) -> None:
        """Set the counter and the signed conversion from counts to radians."""
        self.counter = counter
        self._radians_per_count = direction * tau / counts_per_wheel_revolution
        self._last_raw: int | None = None
        self._total_counts = 0

    def sample(self, raw_count: int, elapsed_sec: float | None) -> tuple[float, float | None]:
        """Return radians since the first sample and average rad/s over the interval."""
        if self._last_raw is None:
            self._last_raw = raw_count
            return 0.0, None

        delta = self.counter.delta(raw_count, self._last_raw)
        self._last_raw = raw_count
        self._total_counts += delta
        position = self._total_counts * self._radians_per_count
        velocity = delta * self._radians_per_count / elapsed_sec if elapsed_sec else None
        return position, velocity


def open_wheel_encoders(
    configs: tuple[WheelEncoderConfig, ...], bus_resources: ExitStack
) -> list[WheelEncoder]:
    """Validate the wiring and open one I²C handle per encoder bus."""
    from smbus2 import SMBus

    locations: set[tuple[int, int]] = set()
    for config in configs:
        bus, address, counts = config.bus, config.address, config.counts_per_wheel_revolution
        if bus is None or address is None or counts is None:
            raise ValueError(
                f"Fill in the bus, address, and counts per wheel revolution for "
                f"{config.joint_name} in payload_drivetrain/constants.py"
            )
        if bus < 0 or not 0x70 <= address <= 0x77 or not isfinite(counts) or counts <= 0:
            raise ValueError(f"Invalid bus, address, or wheel counts for {config.joint_name}")
        if config.direction not in (-1, 1):
            raise ValueError(f"Encoder direction for {config.joint_name} must be +1 or -1")
        if (bus, address) in locations:
            raise ValueError(f"Duplicate encoder address {address:#04x} on bus {bus}")
        locations.add((bus, address))

    buses: dict[int, SMBus] = {}
    wheels = []
    for config in configs:
        bus, address = config.bus, config.address
        try:
            if bus not in buses:
                buses[bus] = bus_resources.enter_context(SMBus())
                buses[bus].open(bus)
            counter = LS7866C(
                buses[bus],
                address=address,
                quadrature_mode=ENCODER_QUADRATURE_MODE,
                counter_bits=ENCODER_COUNTER_BITS,
            )
            counter.configure()
        except (OSError, RuntimeError) as error:
            raise RuntimeError(
                f"Could not configure {config.joint_name} on /dev/i2c-{bus} "
                f"at {address:#04x}: {error}"
            ) from error
        wheels.append(WheelEncoder(counter, config.counts_per_wheel_revolution, config.direction))
    return wheels
