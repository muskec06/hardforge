"""VirtualBoard: owns virtual time, GPIO state, virtual devices and the
scenario timeline, and serves the hf_hal host RPC protocol over TCP."""
from __future__ import annotations

import json
import re
import socket
import threading
from typing import Any, Optional

from hardforge.emu.devices import AnalogSource, Button, I2CDevice, VirtualDevice
from hardforge.emu.scenario import Expectation, Scenario, Step

OP_COST_US = 20
I2C_BYTE_US = 90       # ~100 kHz
UART_BYTE_US = 87      # 115200 baud


class VirtualBoard:
    def __init__(self, scenario: Scenario, devices: list[VirtualDevice]):
        self.scn = scenario
        self.devices: dict[str, VirtualDevice] = {d.name: d for d in devices}
        self.t_us = 0
        self.gpio: dict[str, int] = {}
        self.gpio_dir: dict[str, int] = {}
        self.gpio_trace: list[tuple[int, str, int]] = []
        self.uart: list[tuple[int, int, str]] = []      # (t_ms, port, text)
        self.i2c_count = 0
        self.expectations: list[Expectation] = []
        self.errors: list[str] = []
        self.finished = False
        self._pending: list[Step] = sorted(scenario.steps, key=lambda s: s.at_ms)
        self._sock: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self.port = 0
        self.connected = threading.Event()
        for dev, props in scenario.initial.items():
            self._dev(dev).set(**props)

    # ---------------------------------------------------------- timeline
    @property
    def t_ms(self) -> int:
        return self.t_us // 1000

    def _dev(self, name: str) -> VirtualDevice:
        if name not in self.devices:
            raise KeyError(f"scenario references unknown device '{name}' (have: {', '.join(self.devices)})")
        return self.devices[name]

    def _advance(self, us: int) -> None:
        self.t_us += us
        while self._pending and self._pending[0].at_ms <= self.t_ms:
            self._apply(self._pending.pop(0))
        if self.t_ms >= self.scn.duration_ms:
            self.finish()

    def finish(self) -> None:
        if self.finished:
            return
        for st in self._pending:
            if st.at_ms <= self.scn.duration_ms:
                self._apply(st)
            else:
                self.errors.append(f"step at {st.at_ms} ms is beyond duration {self.scn.duration_ms} ms")
        self._pending = []
        self.finished = True

    def uart_text(self, since_ms: int = 0, port: Optional[int] = None) -> str:
        return "".join(t for ms, p, t in self.uart if ms >= since_ms and (port is None or p == port))

    def _apply(self, st: Step) -> None:
        at = st.at_ms
        try:
            if st.set is not None:
                props = dict(st.set)
                name = props.pop("device")
                self._dev(name).set(**props)
            elif st.expect_gpio is not None:
                pin, want = st.expect_gpio["pin"], int(st.expect_gpio["value"])
                got = self.gpio.get(pin)
                self.expectations.append(Expectation(at_ms=at, kind="gpio", detail=f"{pin} == {want}",
                                                     passed=got == want, observed=got))
            elif st.expect_uart is not None:
                text = self.uart_text(st.expect_uart_since_ms or 0, self.scn.uart_port)
                ok = re.search(st.expect_uart, text, re.M) is not None
                self.expectations.append(Expectation(at_ms=at, kind="uart", detail=f"/{st.expect_uart}/",
                                                     passed=ok, observed=text[-200:]))
            elif st.expect_no_uart is not None:
                text = self.uart_text(st.expect_uart_since_ms or 0, self.scn.uart_port)
                ok = re.search(st.expect_no_uart, text, re.M) is None
                self.expectations.append(Expectation(at_ms=at, kind="no_uart", detail=f"not /{st.expect_no_uart}/",
                                                     passed=ok, observed=text[-200:]))
            elif st.expect_max_toggles is not None:
                pin = st.expect_max_toggles["pin"]
                mx = int(st.expect_max_toggles["max"])
                win = int(st.expect_max_toggles.get("window_ms", at))
                n = sum(1 for t, p, _ in self.gpio_trace if p == pin and at - win <= t <= at)
                self.expectations.append(Expectation(at_ms=at, kind="toggles", detail=f"{pin} <= {mx} edges / {win} ms",
                                                     passed=n <= mx, observed=n))
        except Exception as e:  # scenario authoring error
            self.errors.append(f"step at {at} ms: {e}")

    # ---------------------------------------------------------- HAL ops
    def handle(self, req: dict) -> dict:
        op = req.get("op")
        if op == "hello":
            self._advance(0)
            return {"ok": True, "t": self.t_ms}
        if self.finished:
            return {"ok": True, "exit": True}
        cost = OP_COST_US
        resp: dict[str, Any] = {"ok": True}
        if op == "gpio_init":
            self.gpio_dir[req["pin"]] = int(req.get("dir", 1))
            self.gpio.setdefault(req["pin"], 0)
        elif op == "gpio_write":
            pin, v = req["pin"], int(req["v"])
            if self.gpio_dir.get(pin) != 1:
                self.errors.append(f"t={self.t_ms}ms write to {pin} which is not initialised as output")
            if self.gpio.get(pin) != v:
                self.gpio_trace.append((self.t_ms, pin, v))
            self.gpio[pin] = v
        elif op == "gpio_read":
            pin = req["pin"]
            btn = next((d for d in self.devices.values() if isinstance(d, Button) and d.pin == pin), None)
            resp["v"] = btn.level() if btn else self.gpio.get(pin, 0)
        elif op == "i2c":
            self.i2c_count += 1
            tx = bytes.fromhex(req.get("tx", ""))
            rx_len = int(req.get("rx_len", 0))
            cost += (len(tx) + rx_len + 1) * I2C_BYTE_US
            dev = next((d for d in self.devices.values()
                        if isinstance(d, I2CDevice) and d.addr == int(req["addr"]) and d.bus == int(req.get("bus", 1))),
                       None)
            rx = dev.xfer(tx, rx_len) if dev else None
            if rx is None:
                resp = {"ok": False, "err": "nack"}
            else:
                resp["rx"] = rx.hex()
        elif op == "uart":
            data = bytes.fromhex(req.get("data", "")).decode("utf-8", "replace")
            self.uart.append((self.t_ms, int(req.get("port", 0)), data))
            cost += len(data) * UART_BYTE_US
        elif op == "adc":
            src = next((d for d in self.devices.values() if isinstance(d, AnalogSource) and d.pin == req["pin"]), None)
            resp["mv"] = int(src.mv) if src else 0
        elif op == "millis":
            resp["v"] = self.t_ms
        elif op == "delay":
            cost = int(req.get("ms", 0)) * 1000
        elif op == "wdt_kick":
            pass
        else:
            resp = {"ok": False, "err": f"unknown op {op}"}
        self._advance(cost)
        if self.finished:
            resp["exit"] = True
        return resp

    # ---------------------------------------------------------- server
    def start(self) -> int:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(1)
        self.port = self._sock.getsockname()[1]
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()
        return self.port

    def _serve(self) -> None:
        assert self._sock
        self._sock.settimeout(30)
        try:
            conn, _ = self._sock.accept()
        except OSError:
            return
        self.connected.set()
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        buf = b""
        with conn:
            while True:
                try:
                    chunk = conn.recv(65536)
                except OSError:
                    break
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    try:
                        resp = self.handle(json.loads(line))
                    except Exception as e:
                        resp = {"ok": False, "err": f"bad request: {e}"}
                    try:
                        conn.sendall((json.dumps(resp, separators=(",", ":")) + "\n").encode())
                    except OSError:
                        return

    def stop(self) -> None:
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
        if self._thread:
            self._thread.join(timeout=5)
