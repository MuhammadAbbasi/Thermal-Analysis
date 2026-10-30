"""Radiometric temperatures from DJI R-JPEG (Matrice 4T) via the DJI Thermal SDK."""

from __future__ import annotations

import glob
import math
import os
import subprocess
import tempfile

import numpy as np
from PIL import Image, ImageDraw


def _grid(t: np.ndarray, t_path: str) -> np.ndarray:
    w, h = Image.open(t_path).size
    rw = round(math.sqrt(t.size * w / h))  # raw grid can be smaller than the JPEG (M4T: 640x512 vs 1280x1024)
    return t.reshape(t.size // rw, rw)


def app3_temperatures(t_path: str) -> np.ndarray:
    """°C from the raw uint16 array in the R-JPEG APP3 segments: raw / 64 - 273.15 (M4T, checked on Area 6 frames).

    ponytail: no emissivity/distance/humidity correction; use dji_irp when installed for calibrated values.
    """
    d = open(t_path, "rb").read()
    pos, raw = 2, bytearray()
    while d[pos] == 0xFF and d[pos + 1] != 0xDA:  # header segments, stop at start of scan
        ln = int.from_bytes(d[pos + 2:pos + 4], "big")
        if d[pos + 1] == 0xE3:
            raw += d[pos + 4:pos + 2 + ln]
        pos += 2 + ln
    if not raw:
        raise RuntimeError(f"No APP3 radiometric data in {t_path}")
    return _grid(np.frombuffer(bytes(raw), "<u2") / 64.0 - 273.15, t_path)


def temperatures(t_path: str, th: dict) -> tuple[np.ndarray, str]:
    """Per-pixel °C grid and the method used: DJI SDK dji_irp if available, else the APP3 raw array."""
    exe = th.get("dji_irp", "")
    if exe and os.path.exists(exe):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "t.raw")
            cmd = [exe, "-s", t_path, "-a", "measure", "-o", out, "--measurefmt", "float32",
                   *(str(a) for a in th.get("dji_irp_args", []))]
            r = subprocess.run(cmd, capture_output=True, text=True)
            if not r.returncode and os.path.exists(out):
                return _grid(np.fromfile(out, dtype=np.float32), t_path), "dji_irp"
            print(f"  dji_irp failed on {os.path.basename(t_path)}, using APP3: {r.stderr.strip()[:200]}")
    return app3_temperatures(t_path), "app3_raw"


def inner_quad(quad: list, across: float, along: float) -> list:
    """Shrink a panel quad [c0, c1, c2, c3] (c0->c3 across the module, c0->c1 along the table) by fractions per side."""
    (x0, y0), (x1, y1), _, (x3, y3) = quad
    p = lambda a, b: (x0 + a * (x3 - x0) + b * (x1 - x0), y0 + a * (y3 - y0) + b * (y1 - y0))
    return [p(across, along), p(across, 1 - along), p(1 - across, 1 - along), p(1 - across, along)]


def measure(t_path: str, pixels: list, size: list, th: dict, temp: np.ndarray | None = None) -> dict:
    """Max / reference temperature inside the panel quad (``pixels[1:5]``, JPEG pixel coords).

    The quad is shrunk first (``panel_inset_frac``) so grass/ground at the panel edges is never measured.
    Reference = median of the panel itself (most of a defective panel is still healthy).
    """
    temp, method = temperatures(t_path, th) if temp is None else (temp, "given")
    sx, sy = temp.shape[1] / size[0], temp.shape[0] / size[1]
    quad = inner_quad(pixels[1:5], *th.get("panel_inset_frac", [0.06, 0.1]))
    m = Image.new("1", (temp.shape[1], temp.shape[0]))
    ImageDraw.Draw(m).polygon([(x * sx, y * sy) for x, y in quad], fill=1)
    mask = np.array(m)
    if not mask.any():
        raise RuntimeError(f"Panel polygon is outside {t_path}")
    iy, ix = np.unravel_index(np.argmax(np.where(mask, temp, -np.inf)), temp.shape)
    tmax, ref = float(temp[iy, ix]), float(np.median(temp[mask]))
    hy, hx = np.nonzero(mask & (temp >= ref + th.get("hot_delta_c", 5.0)))
    box = [hx.min() / sx, hy.min() / sy, (hx.max() + 1) / sx, (hy.max() + 1) / sy] if len(hx) else []
    return {
        "max_c": round(tmax, 1), "ref_c": round(ref, 1), "delta_c": round(tmax - ref, 1),
        "t_hot_px": [round((ix + 0.5) / sx, 1), round((iy + 0.5) / sy, 1)],
        "t_hot_box": [round(v, 1) for v in box],
        "temp_method": method,
    }


def find_visual(t_path: str) -> str | None:
    """RGB twin of a thermal frame: same sequence number, nearest timestamp, same or parent folder.

    DJI_20260930113638_0236_T.JPG <-> DJI_20260930113637_0236_V.JPG (timestamps can differ by 1 s).
    """
    _, ts, seq, _ = os.path.basename(t_path).split("_", 3)
    folder = os.path.dirname(t_path)
    for d in (folder, os.path.dirname(folder)):
        hits = glob.glob(os.path.join(d, f"DJI_*_{seq}_V.JPG"))
        if hits:
            return min(hits, key=lambda p: abs(int(os.path.basename(p).split("_")[1]) - int(ts)))
    return None


def severity(delta_c: float, classes: list) -> str:
    """First class whose ΔT threshold is met; ``classes`` = [[min_delta, label], ...] high to low."""
    return next(label for lim, label in classes if delta_c >= lim)


if __name__ == "__main__":
    t = np.full((512, 640), 30.0, dtype=np.float32)
    t[50, 100] = 80.0  # inside the quad once JPEG coords (1280x1024) are halved to the 640x512 grid
    t[300, 600] = 99.0  # hotter, but outside the panel: must be ignored
    t[26, 76] = 95.0  # warm grass on the panel's edge pixel: must be ignored too
    r = measure("", [[0, 0], [150, 50], [250, 50], [250, 150], [150, 150]], [1280, 1024], {}, t)
    assert r["max_c"] == 80.0 and r["ref_c"] == 30.0 and r["t_hot_px"] == [201.0, 101.0], r
    assert severity(25, [[40, "A"], [20, "B"], [0, "C"]]) == "B"
    print("thermal ok")
