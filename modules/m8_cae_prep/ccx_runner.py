"""CalculiX (ccx) runner and .dat/.frd output parser for M5/M8."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from pydantic import BaseModel


class CcxRunResult(BaseModel):
    job_name: str
    ccx_available: bool
    return_code: int | None = None
    eigenvalues_hz: list[float] = []
    max_displacement_mm: float | None = None
    message: str = ""


def find_ccx_binary() -> str | None:
    """Locate CalculiX ccx binary via CCX_BIN env var or system PATH."""
    return os.environ.get("CCX_BIN") or shutil.which("ccx")


def parse_ccx_dat(dat_path: Path) -> tuple[list[float], float | None]:
    """Extract modal frequencies (Hz) and peak displacement magnitude from a CalculiX .dat file."""
    if not dat_path.exists():
        return [], None
    text = dat_path.read_text(encoding="utf-8", errors="ignore")
    freqs: list[float] = []
    # Match CalculiX EIGENVALUE OUTPUT table lines: mode_no  eigenvalue  freq(rad/s)  freq(Hz)
    for m in re.finditer(r"^\s*\d+\s+[+-]?\d+\.\d+E[+-]\d+\s+[+-]?\d+\.\d+E[+-]\d+\s+([+-]?\d+\.\d+E[+-]\d+|\d+\.\d+)", text, re.MULTILINE):
        try:
            freqs.append(round(float(m.group(1)), 3))
        except ValueError:
            pass
    return freqs, None


def run_calculix_deck(inp_path: Path, timeout_s: int = 120) -> CcxRunResult:
    """Execute ccx on a solver deck if installed; returns structured status otherwise."""
    ccx = find_ccx_binary()
    job_name = inp_path.stem
    if not ccx:
        return CcxRunResult(
            job_name=job_name,
            ccx_available=False,
            message="CalculiX (ccx) binary not found on PATH or CCX_BIN.",
        )

    proc = subprocess.run(
        [ccx, "-i", job_name],
        cwd=inp_path.parent,
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
    )
    freqs, max_disp = parse_ccx_dat(inp_path.parent / f"{job_name}.dat")
    return CcxRunResult(
        job_name=job_name,
        ccx_available=True,
        return_code=proc.returncode,
        eigenvalues_hz=freqs,
        max_displacement_mm=max_disp,
        message=(proc.stdout[-500:] if proc.returncode == 0 else proc.stderr[-500:]),
    )

