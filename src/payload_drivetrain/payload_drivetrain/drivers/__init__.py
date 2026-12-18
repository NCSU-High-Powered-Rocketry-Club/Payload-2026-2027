"""Hardware drivers for the Payload rover drivetrain."""

# smbus2 needs Linux's fcntl. Keep the encoder math usable on development machines.
try:
    from smbus2 import SMBus, i2c_msg
except ImportError:
    SMBus = None
    i2c_msg = None

__all__ = ["SMBus", "i2c_msg"]
