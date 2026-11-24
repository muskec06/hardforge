"""Firmware build adapters with structured diagnostics (file/line/message)
so the agent can repair compile errors precisely."""
from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

VHAL = Path(__file__).resolve().parents[2] / "vhal"
_DIAG = re.compile(r"^(?P<file>[^:\n]+):(?P<line>\d+):(?:(?P<col>\d+):)?\s*(?P<sev>error|warning|note|fatal error):\s*(?P<msg>.*)$", re.M)


@dataclass
class Diagnostic:
    file: str
    line: int
    col: int
    severity: str
    message: str


@dataclass
class BuildResult:
    ok: bool
    available: bool
    builder: str
    command: list[str] = field(default_factory=list)
    output: str = ""
    artifact: Optional[str] = None
    diagnostics: list[Diagnostic] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["output"] = self.output[-6000:]
        return d

    @property
    def errors(self) -> list[Diagnostic]:
        return [d for d in self.diagnostics if "error" in d.severity]


def parse_diagnostics(text: str, root: Path) -> list[Diagnostic]:
    out = []
    for m in _DIAG.finditer(text):
        f = m.group("file")
        try:
            f = str(Path(f).resolve().relative_to(root))
        except ValueError:
            pass
        out.append(Diagnostic(f, int(m.group("line")), int(m.group("col") or 0), m.group("sev"), m.group("msg").strip()))
    return out


class HostBuilder:
    """Builds firmware + host vHAL into a native executable for virtual-board runs."""
    name = "host"

    def __init__(self, cc: str = "cc", extra_flags: list[str] | None = None):
        self.cc = shutil.which(cc) or shutil.which("gcc") or shutil.which("clang")
        self.extra = extra_flags or []

    def build(self, project_root: Path, fw_dir: Path, sources: list[str], include_dirs: list[str], out_dir: Path) -> BuildResult:
        if not self.cc:
            return BuildResult(False, False, self.name, output="no host C compiler found")
        out_dir.mkdir(parents=True, exist_ok=True)
        srcs: list[str] = []
        for pattern in sources:
            srcs += [str(p) for p in sorted(fw_dir.glob(pattern))]
        if not srcs:
            return BuildResult(False, True, self.name, output=f"no sources match {sources} in {fw_dir}")
        exe = out_dir / "firmware_host"
        cmd = [self.cc, "-std=c11", "-O1", "-g", "-Wall", "-Wextra", "-Wno-unused-parameter",
               "-fsanitize=address,undefined", "-fno-omit-frame-pointer", "-DHF_HOST=1",
               f"-I{VHAL / 'include'}", *[f"-I{fw_dir / d}" for d in include_dirs],
               *srcs, str(VHAL / "host" / "hf_hal_host.c"), "-o", str(exe), *self.extra]
        p = subprocess.run(cmd, capture_output=True, text=True, cwd=project_root)
        if p.returncode != 0 and "sanitize" in p.stderr and "cannot find" in p.stderr:
            cmd = [c for c in cmd if not c.startswith("-fsanitize")]
            p = subprocess.run(cmd, capture_output=True, text=True, cwd=project_root)
        out = p.stdout + p.stderr
        return BuildResult(p.returncode == 0, True, self.name, cmd, out, str(exe) if p.returncode == 0 else None,
                           parse_diagnostics(out, project_root))


class ArmGccBuilder:
    """Cross-compiles for the real MCU (CMake project expected in fw_dir)."""
    name = "arm-gcc"

    def build(self, project_root: Path, fw_dir: Path, out_dir: Path) -> BuildResult:
        if not shutil.which("arm-none-eabi-gcc") or not shutil.which("cmake"):
            return BuildResult(False, False, self.name, output="arm-none-eabi-gcc / cmake not installed")
        bdir = out_dir / "arm"
        cfg = ["cmake", "-S", str(fw_dir), "-B", str(bdir), "-DCMAKE_BUILD_TYPE=Debug",
               "-DCMAKE_TOOLCHAIN_FILE=cmake/arm-none-eabi.cmake", f"-DHF_VHAL={VHAL}"]
        p1 = subprocess.run(cfg, capture_output=True, text=True)
        p2 = subprocess.run(["cmake", "--build", str(bdir), "-j"], capture_output=True, text=True) if p1.returncode == 0 else p1
        out = p1.stdout + p1.stderr + (p2.stdout + p2.stderr if p2 is not p1 else "")
        elf = next(iter(sorted(bdir.glob("*.elf"))), None)
        return BuildResult(p2.returncode == 0, True, self.name, cfg, out, str(elf) if elf else None,
                           parse_diagnostics(out, project_root))


class PlatformIOBuilder:
    name = "platformio"

    def build(self, project_root: Path, fw_dir: Path, out_dir: Path, env: str = "") -> BuildResult:
        if not shutil.which("pio"):
            return BuildResult(False, False, self.name, output="platformio not installed")
        cmd = ["pio", "run", "-d", str(fw_dir)] + (["-e", env] if env else [])
        p = subprocess.run(cmd, capture_output=True, text=True)
        out = p.stdout + p.stderr
        elf = next(iter(sorted((fw_dir / ".pio" / "build").glob("*/firmware.elf"))), None)
        return BuildResult(p.returncode == 0, True, self.name, cmd, out, str(elf) if elf else None,
                           parse_diagnostics(out, project_root))


class EspIdfBuilder:
    name = "esp-idf"

    def build(self, project_root: Path, fw_dir: Path, out_dir: Path) -> BuildResult:
        if not shutil.which("idf.py"):
            return BuildResult(False, False, self.name, output="ESP-IDF (idf.py) not in PATH")
        cmd = ["idf.py", "-C", str(fw_dir), "build"]
        p = subprocess.run(cmd, capture_output=True, text=True)
        out = p.stdout + p.stderr
        elf = next(iter(sorted((fw_dir / "build").glob("*.elf"))), None)
        return BuildResult(p.returncode == 0, True, self.name, cmd, out, str(elf) if elf else None,
                           parse_diagnostics(out, project_root))


TARGET_BUILDERS = {"arm-gcc": ArmGccBuilder, "platformio": PlatformIOBuilder, "esp-idf": EspIdfBuilder}
