"""Project = a folder with `hardforge.yaml`. Paths are always resolved inside
the project root (the agent can never write outside it)."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from hardforge.core import yamlio
from pydantic import BaseModel, Field


class FirmwareConfig(BaseModel):
    dir: str = "firmware"
    sources: list[str] = Field(default_factory=lambda: ["src/*.c"])
    include_dirs: list[str] = Field(default_factory=lambda: ["include"])
    target_builder: str = "arm-gcc"      # arm-gcc | platformio | esp-idf | cmake
    pin_header: str = "include/board_pins.h"
    goal: str = ""                         # natural-language firmware spec for the agent


class EmulationConfig(BaseModel):
    backends: list[str] = Field(default_factory=lambda: ["host"])  # host | renode | wokwi | qemu
    scenarios: str = "tests/*.yaml"
    max_virtual_ms: int = 60_000


class AgentConfig(BaseModel):
    enabled: bool = False
    provider: str = "anthropic"
    model: str = "claude-sonnet-5-5"
    max_iterations: int = 6
    max_tool_calls: int = 60


class ProjectConfig(BaseModel):
    name: str
    description: str = ""
    netlist: str = "hardware/board.net"
    schematic: Optional[str] = None
    mcu_ref: Optional[str] = None
    firmware: FirmwareConfig = Field(default_factory=FirmwareConfig)
    emulation: EmulationConfig = Field(default_factory=EmulationConfig)
    agent: AgentConfig = Field(default_factory=AgentConfig)
    checks: dict[str, Any] = Field(default_factory=dict)


class PathEscapeError(PermissionError):
    pass


class Project:
    CONFIG = "hardforge.yaml"

    def __init__(self, root: Path | str):
        self.root = Path(root).resolve()
        cfg_path = self.root / self.CONFIG
        if not cfg_path.exists():
            raise FileNotFoundError(f"{cfg_path} not found")
        self.config = ProjectConfig(**(yamlio.load(cfg_path) or {}))
        self.build_dir = self.root / ".hardforge"
        self.build_dir.mkdir(exist_ok=True)

    def path(self, rel: str | Path) -> Path:
        p = (self.root / rel).resolve()
        if p != self.root and self.root not in p.parents:
            raise PathEscapeError(f"path escapes project root: {rel}")
        return p

    @property
    def firmware_dir(self) -> Path:
        return self.path(self.config.firmware.dir)

    def scenario_files(self) -> list[Path]:
        return sorted(self.root.glob(self.config.emulation.scenarios))
