"""Read wheel counters and track each wheel's motion."""

from __future__ import annotations

from contextlib import ExitStack
from math import tau
from time import monotonic

from payload_drivetrain.constants import WheelEncoderConfig
from payload_drivetrain.drivers import SMBus
from payload_drivetrain.drivers.ls7866c import LS7866C


class WheelEncoder:
    """Track one wheel relative to its first successful poll."""

    def __init__(
        self, config: WheelEncoderConfig, buses: dict[int, SMBus], bus_resources: ExitStack
    ) -> None:
        """Connect and configure this wheel's LS7866C.

        Args:
            config: Wiring and calibration for this wheel.
            buses: Open I²C connections keyed by bus number and shared by the wheels.
            bus_resources: Exit stack that closes the shared connections.
        """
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
            if config.bus not in buses:
                bus = bus_resources.enter_context(SMBus())
                bus.open(config.bus)
                buses[config.bus] = bus
            self._counter = LS7866C(buses[config.bus], address=config.address)
            if not self._counter.configure():
                self.startup_error = f"Register readback failed for {self.joint_name}"
        except OSError as error:
            self.startup_error = f"Could not configure {self.joint_name}: {error}"

    def poll(self) -> bool:
        """Update this wheel from one counter read.

        Returns:
            True on success or False if the read fails and the sample stays unchanged.
        """
        start = monotonic()
        try:
            raw = self._counter.read_count_raw()
        except OSError:
            return False

        # Approximate the sample time using the midpoint of the I²C transaction.
        sample_time = (start + monotonic()) / 2
        if self._last_raw is not None and self._last_time is not None:
            delta = self._counter.delta(raw, self._last_raw)
            self._total_counts += delta
            elapsed = sample_time - self._last_time
            self._velocity = delta * self._radians_per_count / elapsed if elapsed else None
        self._last_raw = raw
        self._last_time = sample_time
        return True

    def get_position(self) -> float:
        """Read the cached wheel position.

        Returns:
            Angle in radians relative to the first successful poll.
        """
        return self._total_counts * self._radians_per_count

    def get_velocity(self) -> float | None:
        """Read the cached wheel velocity.

        Returns:
            Average angular velocity in rad/s, or None without two timed samples.
        """
        return self._velocity
