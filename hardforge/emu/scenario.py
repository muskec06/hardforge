"""Test scenarios: YAML files describing stimuli (device property changes,
fault injection) and expectations (GPIO levels, UART output, timing) on a
virtual timeline. The same scenario drives every emulator backend."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

import yaml
from pydantic import BaseModel, Field, model_validator


class Step(BaseModel):
    at_ms: int
    set: Optional[dict[str, Any]] = None              # {device: U2, temperature_c: 17}
    expect_gpio: Optional[dict[str, Any]] = None      # {pin: RELAY_CTRL, value: 1}
    expect_uart: Optional[str] = None                 # regex over UART output so far
    expect_uart_since_ms: Optional[int] = None
    expect_no_uart: Optional[str] = None
    expect_max_toggles: Optional[dict[str, Any]] = None  # {pin: X, max: 4, window_ms: 10000}
    note: str = ""

    @model_validator(mode="after")
    def _one_action(self):
        acts = [self.set, self.expect_gpio, self.expect_uart, self.expect_no_uart, self.expect_max_toggles]
        if sum(a is not None for a in acts) != 1:
            raise ValueError(f"step at {self.at_ms} ms must have exactly one action")
        return self


class DeviceSpec(BaseModel):
    model: str
    name: str
    props: dict[str, Any] = Field(default_factory=dict)


class Scenario(BaseModel):
    name: str
    description: str = ""
    duration_ms: int = 10_000
    devices: list[DeviceSpec] = Field(default_factory=list)   # extra / override devices
    initial: dict[str, dict[str, Any]] = Field(default_factory=dict)  # device -> props at t=0
    steps: list[Step] = Field(default_factory=list)
    uart_port: Optional[int] = None

    @classmethod
    def load(cls, path: Path | str) -> "Scenario":
        data = yaml.safe_load(Path(path).read_text())
        return cls(**data)


class Expectation(BaseModel):
    at_ms: int
    kind: str
    detail: str
    passed: bool
    observed: Any = None


class ScenarioResult(BaseModel):
    scenario: str
    backend: str
    passed: bool
    duration_ms: int
    expectations: list[Expectation] = Field(default_factory=list)
    uart: str = ""
    gpio_trace: list[tuple[int, str, int]] = Field(default_factory=list)
    i2c_count: int = 0
    errors: list[str] = Field(default_factory=list)
    firmware_stderr: str = ""
    exit_code: Optional[int] = None

    def summary(self) -> str:
        bad = [e for e in self.expectations if not e.passed]
        head = f"[{'PASS' if self.passed else 'FAIL'}] {self.scenario} ({self.backend}, {self.duration_ms} ms virtual)"
        lines = [head]
        for e in bad:
            lines.append(f"  - t={e.at_ms}ms {e.kind}: {e.detail} (observed: {e.observed})")
        for err in self.errors:
            lines.append(f"  ! {err}")
        return "\n".join(lines)
