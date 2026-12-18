"""I²C driver for the LS7866C quadrature counter."""

from payload_drivetrain.drivers import SMBus, i2c_msg
from payload_drivetrain.drivers import constants as chip


class LS7866C:
    """Free-running quadrature counter with x1, x2, or x4 decoding.

    Configuration is fixed for the lifetime of this instance. Bus errors propagate
    to the caller.
    """

    def __init__(
        self,
        bus: SMBus,
        address: int = chip.MIN_ADDRESS,
        quadrature_mode: str = chip.QUADRATURE_MODE,
        counter_bits: int = chip.COUNTER_BITS,
    ) -> None:
        """Store the bus and counter configuration.

        Args:
            bus: Open SMBus connection or compatible bus with an i2c_rdwr method.
            address: Seven-bit address from 0x70 to 0x77, selected by
                `0x70 | (A2 << 2) | (A1 << 1) | A0`.
            quadrature_mode: Encoder multiplication of "x1", "x2", or "x4".
            counter_bits: Counter width of 8, 16, 24, or 32 bits.
        """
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

        Args:
            register: Address of the register to write.
            *data: Bytes to write in order.
        """
        message = i2c_msg.write(self.address, [register, *data])
        self.bus.i2c_rdwr(message)

    def read_register(self, register: int, length: int) -> bytes:
        """Read register bytes using one combined I²C transaction.

        Args:
            register: Address of the register to read.
            length: Number of bytes to read.

        Returns:
            Bytes read from the register.
        """
        # A STOP between these messages would reset the register pointer to 0.
        select = i2c_msg.write(self.address, [register])
        response = i2c_msg.read(self.address, length)
        self.bus.i2c_rdwr(select, response)
        return bytes(response)

    def configure(self) -> bool:
        """Reset the device and configure it for free-running quadrature mode.

        Disable Z/index and flag outputs and clear the count and status.

        Returns:
            True if register readback matches the requested configuration.
        """
        self.write_register(chip.REG_TPR, chip.TPR_MASTER_RESET)
        mcr0 = chip.QUADRATURE_CODES[self.quadrature_mode]
        mcr1 = chip.WIDTH_CODES[self.counter_bits]
        # MCR1 bits 7 and 6 remain 0: CNTR snapshots DSTR without clearing status.
        self.write_register(chip.REG_MCR0, mcr0)
        self.write_register(chip.REG_MCR1, mcr1)
        self.write_register(chip.REG_FCR, 0)
        if not self.verify_configuration(mcr0, mcr1):
            return False
        self.reset_count_and_status()
        return True

    def verify_configuration(self, expected_mcr0: int, expected_mcr1: int) -> bool:
        """Verify the mode registers and disabled flag outputs.

        Args:
            expected_mcr0: Expected quadrature mode register value.
            expected_mcr1: Expected counter configuration register value.

        Returns:
            True if both mode registers match and FCR is zero.
        """
        return (
            self.read_register(chip.REG_MCR0, 1)[0] == expected_mcr0
            and self.read_register(chip.REG_MCR1, 1)[0] == expected_mcr1
            and self.read_register(chip.REG_FCR, 1)[0] == 0
        )

    def reset_count_and_status(self) -> None:
        """Clear the counter and accumulated status flags."""
        self.write_register(chip.REG_TPR, chip.TPR_RESET_COUNTER | chip.TPR_RESET_STATUS)

    def read_count_raw(self) -> int:
        """Read the counter and snapshot status into SSTR.

        Returns:
            Unsigned count at the configured counter width.
        """
        data = self.read_register(chip.REG_CNTR, self.counter_bytes)
        return int.from_bytes(data, byteorder="big", signed=False)

    def read_count(self) -> int:
        """Read and interpret the current counter value.

        Returns:
            Signed count using the counter's two's-complement representation.
        """
        return self.raw_to_signed(self.read_count_raw())

    def raw_to_signed(self, raw_count: int) -> int:
        """Interpret a raw count within the configured counter width.

        Args:
            raw_count: Unsigned counter value.

        Returns:
            The equivalent signed count.
        """
        sign_bit = self.modulus >> 1
        return raw_count - self.modulus if raw_count & sign_bit else raw_count

    def delta(self, new_raw: int, old_raw: int) -> int:
        """Calculate the change between two raw samples across rollover.

        Actual movement between samples must be less than half the counter range
        in either direction.

        Args:
            new_raw: Latest unsigned counter sample.
            old_raw: Previous unsigned counter sample.

        Returns:
            Signed change in counts.
        """
        half_range = self.modulus >> 1
        return (new_raw - old_raw + half_range) % self.modulus - half_range

    def read_status(self) -> chip.CounterStatus:
        """Read SSTR, which represents the most recent counter-read snapshot.

        Read the count first to refresh the snapshot. Reading status does not
        clear accumulated flags.

        Returns:
            Status flags captured by the most recent counter read.
        """
        return chip.CounterStatus(self.read_register(chip.REG_SSTR, 1)[0])
