"""LS7866C register map and configuration codes."""

from enum import IntFlag

MIN_ADDRESS = 0x70
QUADRATURE_MODE = "x4"
COUNTER_BITS = 32

REG_MCR0 = 0x00
REG_MCR1 = 0x01
REG_FCR = 0x02
REG_TPR = 0x05
REG_CNTR = 0x07
REG_SSTR = 0x08

TPR_RESET_COUNTER = 1 << 0
TPR_RESET_STATUS = 1 << 5
TPR_MASTER_RESET = 1 << 7

QUADRATURE_CODES = {"x1": 0b01, "x2": 0b10, "x4": 0b11}
WIDTH_CODES = {32: 0b00, 24: 0b01, 16: 0b10, 8: 0b11}


class CounterStatus(IntFlag):
    """Flags captured in SSTR when the counter is read."""

    POWER_LOSS = 1 << 0
    COUNT_ENABLED = 1 << 1
    INDEX = 1 << 2
    EQUAL_IDR0 = 1 << 3
    EQUAL_IDR1 = 1 << 4
    BORROW = 1 << 5
    CARRY = 1 << 6
    COUNTING_UP = 1 << 7
