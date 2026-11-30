"""I²C driver for the LS7866C quadrature counter."""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

if TYPE_CHECKING:
    from smbus2 import SMBus

__all__ = ["LS7866C"]


class LS7866C:
    """Free-running quadrature counter with x1, x2, or x4 decoding.

    Args:
        bus: Open smbus2 SMBus instance (or compatible ``i2c_rdwr`` bus).
        address: Seven-bit address, 0x70 through 0x77. Address pins select
            ``0x70 | (A2 << 2) | (A1 << 1) | A0``.
        quadrature_mode: Encoder multiplication: "x1", "x2", or "x4".
        counter_bits: Counter width: 8, 16, 24, or 32 bits.

    Configuration is fixed for the lifetime of this instance; construct a
    new instance to change it. Bus errors propagate to the caller.

    """

    REG_MCR0 = 0x00
    REG_MCR1 = 0x01
    REG_FCR = 0x02
    REG_TPR = 0x05
    REG_CNTR = 0x07
    REG_SSTR = 0x08

    TPR_RESET_COUNTER = 1 << 0
    TPR_RESET_STATUS = 1 << 5
    TPR_MASTER_RESET = 1 << 7

    QUADRATURE_CODES: ClassVar[dict[str, int]] = {"x1": 0b01, "x2": 0b10, "x4": 0b11}
    WIDTH_CODES: ClassVar[dict[int, int]] = {32: 0b00, 24: 0b01, 16: 0b10, 8: 0b11}

    def __init__(
        self,
        bus: SMBus,
        address: int = 0x70,
        quadrature_mode: str = "x4",
        counter_bits: int = 32,
    ) -> None:
        """Store the bus and validate the requested counter configuration."""
        if type(address) is not int or not 0x70 <= address <= 0x77:
            raise ValueError("address must be an integer from 0x70 to 0x77")
        if not isinstance(quadrature_mode, str) or quadrature_mode not in self.QUADRATURE_CODES:
            raise ValueError('quadrature_mode must be "x1", "x2", or "x4"')
        if type(counter_bits) is not int or counter_bits not in self.WIDTH_CODES:
            raise ValueError("counter_bits must be 8, 16, 24, or 32")
        self.bus = bus
        self.address = address
        self.quadrature_mode = quadrature_mode
        self.counter_bits = counter_bits
        self.counter_bytes = counter_bits // 8
        self.modulus = 1 << counter_bits

    def write_register(self, register: int, *data: int) -> None:
        """Write bytes to a register.

        Direct configuration writes must remain consistent with this
        instance's counter width and quadrature mode.
        """
        from smbus2 import i2c_msg

        message = i2c_msg.write(self.address, [register, *data])
        self.bus.i2c_rdwr(message)

    def read_register(self, register: int, length: int) -> bytes:
        """Read register bytes using one combined I²C transaction."""
        from smbus2 import i2c_msg

        # A STOP between these messages would reset the register pointer to 0.
        select = i2c_msg.write(self.address, [register])
        response = i2c_msg.read(self.address, length)
        self.bus.i2c_rdwr(select, response)
        return bytes(response)

    def configure(self) -> None:
        """Reset and configure the device, verifying configuration readback.

        Uses free-running quadrature mode with Z/index and flag outputs disabled.
        Clears count and status, including any previous position.
        """
        self.write_register(self.REG_TPR, self.TPR_MASTER_RESET)
        mcr0 = self.QUADRATURE_CODES[self.quadrature_mode]
        mcr1 = self.WIDTH_CODES[self.counter_bits]
        # MCR1 bits 7 and 6 remain 0: CNTR snapshots DSTR without clearing status.
        self.write_register(self.REG_MCR0, mcr0)
        self.write_register(self.REG_MCR1, mcr1)
        self.write_register(self.REG_FCR, 0)
        self.verify_configuration(mcr0, mcr1)
        self.reset_count_and_status()

    def verify_configuration(self, expected_mcr0: int, expected_mcr1: int) -> None:
        """Verify mode registers and disabled flag outputs (FCR=0)."""
        actual = {
            "MCR0": self.read_register(self.REG_MCR0, 1)[0],
            "MCR1": self.read_register(self.REG_MCR1, 1)[0],
            "FCR": self.read_register(self.REG_FCR, 1)[0],
        }
        expected = {"MCR0": expected_mcr0, "MCR1": expected_mcr1, "FCR": 0}
        if actual != expected:
            raise RuntimeError(
                f"LS7866C register verification failed: expected {expected}, read {actual}"
            )

    def reset_count_and_status(self) -> None:
        """Clear the counter and accumulated status flags."""
        self.write_register(self.REG_TPR, self.TPR_RESET_COUNTER | self.TPR_RESET_STATUS)

    def read_count_raw(self) -> int:
        """Read an unsigned count and snapshot status into SSTR."""
        data = self.read_register(self.REG_CNTR, self.counter_bytes)
        return int.from_bytes(data, byteorder="big", signed=False)

    def read_count(self) -> int:
        """Read the count as a signed, two's-complement integer."""
        return self.raw_to_signed(self.read_count_raw())

    def raw_to_signed(self, raw_count: int) -> int:
        """Interpret a raw count within the configured counter width."""
        sign_bit = self.modulus >> 1
        return raw_count - self.modulus if raw_count & sign_bit else raw_count

    def delta(self, new_raw: int, old_raw: int) -> int:
        """Return the signed change between two raw samples across rollover.

        Actual movement between samples must be strictly less than half the
        counter range in either direction; larger movements are ambiguous.
        """
        half_range = self.modulus >> 1
        return (new_raw - old_raw + half_range) % self.modulus - half_range

    def read_status(self) -> dict[str, int | bool]:
        """Read SSTR, which represents the most recent counter-read snapshot.

        Read the count first to refresh the snapshot. Reading status does not
        clear accumulated flags.
        """
        value = self.read_register(self.REG_SSTR, 1)[0]
        return {
            "raw": value,
            "power_loss": bool(value & (1 << 0)),
            "count_enabled": bool(value & (1 << 1)),
            "index": bool(value & (1 << 2)),
            "equal_idr0": bool(value & (1 << 3)),
            "equal_idr1": bool(value & (1 << 4)),
            "borrow": bool(value & (1 << 5)),
            "carry": bool(value & (1 << 6)),
            "counting_up": bool(value & (1 << 7)),
        }
