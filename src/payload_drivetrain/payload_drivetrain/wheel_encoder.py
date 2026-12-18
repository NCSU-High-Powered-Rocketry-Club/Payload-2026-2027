"""Read wheel counters and track each wheel's motion."""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import ExitStack
from math import tau
from time import monotonic

from payload_drivetrain.constants import WheelEncoderConfig
from payload_drivetrain.drivers import SMBus
from payload_drivetrain.drivers.ls7866c import LS7866C


class EncoderBuses:
    """Share one I2C connection per bus for the lifetime of a drivetrain."""

    def __init__(self) -> None:
        """Open connections only when an encoder needs them."""
        self._buses: dict[int, SMBus] = {}
        self._resources = ExitStack()

    def get(self, number: int) -> SMBus:
        """Return the open connection for this bus number."""
        if number not in self._buses:
            bus = self._resources.enter_context(SMBus())
            bus.open(number)
            self._buses[number] = bus
        return self._buses[number]

    def close(self) -> None:
        """Release all open bus handles."""
        self._resources.close()
        self._buses.clear()


class WheelEncoder:
    """Track one wheel relative to its first successful poll."""

    def __init__(self, config: WheelEncoderConfig, buses: EncoderBuses) -> None:
        """Connect and configure this wheel's LS7866C."""
        self.joint_name = config.joint_name
        self.startup_error: str | None = None
        if SMBus is None:
            self.startup_error = "Wheel encoders require python3-smbus2 on Linux"
            return

        self._radians_per_count = config.direction * tau / config.counts_per_wheel_revolution
        self._last_raw: int | None = None
        self._last_time: float | None = None
        self._total_counts = 0
        self._velocity: float | None = None
        try:
            self._counter = LS7866C(buses.get(config.bus), address=config.address)
            if not self._counter.configure():
                self.startup_error = f"Register readback failed for {self.joint_name}"
        except OSError as error:
            self.startup_error = f"Could not configure {self.joint_name}: {error}"

    def poll(self) -> bool:
        """Update this wheel from one counter read."""
        return self.poll_all((self,))

    @staticmethod
    def poll_all(encoders: Sequence[WheelEncoder]) -> bool:
        """Read every counter before committing a sample at the midpoint of the poll."""
        start = monotonic()
        try:
            counts = [encoder._counter.read_count_raw() for encoder in encoders]
        except OSError:
            return False

        sample_time = (start + monotonic()) / 2
        for encoder, raw in zip(encoders, counts, strict=True):
            encoder._update(raw, sample_time)
        return True

    def _update(self, raw: int, sample_time: float) -> None:
        if self._last_raw is not None and self._last_time is not None:
            delta = self._counter.delta(raw, self._last_raw)
            self._total_counts += delta
            elapsed = sample_time - self._last_time
            self._velocity = delta * self._radians_per_count / elapsed if elapsed else None
        self._last_raw = raw
        self._last_time = sample_time

    def get_position(self) -> float:
        """Return the angle in radians since the first poll."""
        return self._total_counts * self._radians_per_count

    def get_velocity(self) -> float | None:
        """Return average rad/s, or None until two samples are available."""
        return self._velocity
