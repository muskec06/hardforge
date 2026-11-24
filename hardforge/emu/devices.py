"""Virtual device models ("virtual drivers' counterparts"). Each model is a
register-accurate behavioural model of a real part, with fault injection
(absent device, bus errors, stuck values) so firmware error paths get tested."""
from __future__ import annotations

import random
from typing import Any, Optional


class VirtualDevice:
    kind = "generic"

    def __init__(self, name: str, **props: Any):
        self.name = name
        self.present = True
        self.i2c_error_rate = 0.0
        self.rng = random.Random(1234)
        self.set(**props)

    def set(self, **props: Any) -> None:
        for k, v in props.items():
            if not hasattr(self, k):
                raise AttributeError(f"{type(self).__name__} has no property '{k}'")
            setattr(self, k, v)

    def state(self) -> dict:
        return {k: v for k, v in vars(self).items() if not k.startswith("_") and k not in ("rng",)}


class I2CDevice(VirtualDevice):
    kind = "i2c"

    def __init__(self, name: str, bus: int, addr: int, **props: Any):
        self.bus, self.addr = bus, addr
        super().__init__(name, **props)

    def xfer(self, tx: bytes, rx_len: int) -> Optional[bytes]:
        """Return rx bytes, or None for NACK."""
        if not self.present:
            return None
        if self.i2c_error_rate and self.rng.random() < self.i2c_error_rate:
            return None
        return self.transfer(tx, rx_len)

    def transfer(self, tx: bytes, rx_len: int) -> bytes:  # pragma: no cover - abstract
        raise NotImplementedError


class TMP102(I2CDevice):
    """TI TMP102: pointer register + 16-bit registers, 12-bit temp, 0.0625 °C/LSB."""

    def __init__(self, name: str, bus: int = 1, addr: int = 0x48, temperature_c: float = 25.0, **props):
        self.temperature_c = temperature_c
        self._ptr = 0
        self._regs = {1: 0x60A0, 2: 0x4B00, 3: 0x5000}
        super().__init__(name, bus, addr, **props)

    def _temp_raw(self) -> int:
        raw = int(round(self.temperature_c / 0.0625)) & 0xFFF
        return (raw << 4) & 0xFFFF

    def transfer(self, tx: bytes, rx_len: int) -> bytes:
        if tx:
            self._ptr = tx[0] & 0x03
            if len(tx) >= 3 and self._ptr != 0:
                self._regs[self._ptr] = (tx[1] << 8) | tx[2]
        val = self._temp_raw() if self._ptr == 0 else self._regs[self._ptr]
        data = bytes([(val >> 8) & 0xFF, val & 0xFF])
        return (data * ((rx_len + 1) // 2))[:rx_len]


class AT24C02(I2CDevice):
    """256-byte I2C EEPROM, 8-byte page writes, sequential read."""

    def __init__(self, name: str, bus: int = 1, addr: int = 0x50, **props):
        self.mem = bytearray([0xFF] * 256)
        self._ptr = 0
        self.write_count = 0
        super().__init__(name, bus, addr, **props)

    def transfer(self, tx: bytes, rx_len: int) -> bytes:
        if tx:
            self._ptr = tx[0]
            payload = tx[1:]
            page = self._ptr & 0xF8
            for i, b in enumerate(payload):
                self.mem[page | ((self._ptr + i) & 0x07)] = b
            if payload:
                self.write_count += 1
        out = bytes(self.mem[(self._ptr + i) & 0xFF] for i in range(rx_len))
        self._ptr = (self._ptr + rx_len) & 0xFF
        return out

    def state(self) -> dict:
        s = super().state()
        s["mem"] = self.mem[:32].hex()
        return s


class Button(VirtualDevice):
    kind = "gpio_in"

    def __init__(self, name: str, pin: str, pressed: bool = False, active_low: bool = True, **props):
        self.pin, self.pressed, self.active_low = pin, pressed, active_low
        super().__init__(name, **props)

    def level(self) -> int:
        return int(self.pressed) ^ int(self.active_low)


class AnalogSource(VirtualDevice):
    kind = "adc"

    def __init__(self, name: str, pin: str, mv: int = 0, **props):
        self.pin, self.mv = pin, mv
        super().__init__(name, **props)


MODELS = {"TMP102": TMP102, "AT24C02": AT24C02, "Button": Button, "AnalogSource": AnalogSource}


def create(model: str, name: str, **kw) -> VirtualDevice:
    if model not in MODELS:
        raise KeyError(f"no virtual model '{model}' (available: {', '.join(MODELS)})")
    return MODELS[model](name, **kw)
