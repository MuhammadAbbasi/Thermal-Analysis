"""Hotspot candidates from a thermal orthomosaic (palette image + .tfw world file).

Detection is relative: each panel is compared with the median of its own string,
so it survives palette span, time of day and weather changes between flights.
"""

from __future__ import annotations

import math
import os
from collections import defaultdict
from statistics import median

import numpy as np
from PIL import Image, ImageDraw

from pv_inspect.cad import Panel

Image.MAX_IMAGE_PIXELS = None


class Ortho:
    def __init__(self, path: str):
        a, _, _, e, c, f = (float(v) for v in open(os.path.splitext(path)[0] + ".tfw").read().split())
        self.a, self.e, self.c, self.f = a, e, c, f
        # ponytail: whole ortho in RAM (~1.4 GB for Lotto 5); switch to windowed reads if orthos grow
        self.img = Image.open(path)
        self.img.load()
        self.extent = (c, f + e * self.img.height, c + a * self.img.width, f)

    def to_px(self, x: float, y: float) -> tuple[float, float]:
        return (x - self.c) / self.a, (y - self.f) / self.e

    def to_world(self, px: float, py: float) -> tuple[float, float]:
        return self.c + px * self.a, self.f + py * self.e


def _sample(ortho: Ortho, heat, alpha, quad):
    """Heat values, pixel coords (absolute) and coverage inside a world quad."""
    pts = [ortho.to_px(*p) for p in quad]
    x0, y0 = max(0, math.floor(min(p[0] for p in pts))), max(0, math.floor(min(p[1] for p in pts)))
    x1, y1 = min(heat.shape[1], math.ceil(max(p[0] for p in pts))), min(heat.shape[0], math.ceil(max(p[1] for p in pts)))
    if x1 - x0 < 3 or y1 - y0 < 3:
        return None
    m = Image.new("1", (x1 - x0, y1 - y0))
    ImageDraw.Draw(m).polygon([(p[0] - x0, p[1] - y0) for p in pts], fill=1)
    inside = np.array(m)
    mask = inside & (alpha[y0:y1, x0:x1] > 0)
    if mask.sum() < 0.9 * inside.sum():  # outside the ortho or no-data
        return None
    ys, xs = np.nonzero(mask)
    return heat[y0:y1, x0:x1][mask].astype(np.int16), xs + x0, ys + y0


def _classify(panel: Panel, hx, hy, frac: float) -> str:
    """Rough defect type from hot-pixel spread; the reviewer can override it."""
    q = panel.quad()
    ux, uy = q[3][0] - q[0][0], q[3][1] - q[0][1]  # across the module (long side)
    span = (np.max(hx * ux + hy * uy) - np.min(hx * ux + hy * uy)) / (ux * ux + uy * uy)
    if span > 0.6 and frac > 0.15:
        return "Substring heating (bypass diode)"
    if frac > 0.05:
        return "Multi-cell hotspot"
    return "Cell hotspot"


def detect(ortho: Ortho, panels: dict[str, Panel], cfg: dict) -> list[dict]:
    d = cfg["detect"]
    heat = np.asarray(ortho.img.getchannel(d.get("heat_channel", 1)))
    alpha = np.asarray(ortho.img.getchannel("A")) if "A" in ortho.img.getbands() else np.full_like(heat, 255)
    ix, iy = d.get("inset_m", [0.2, 0.12])
    inset = (ix, iy, d.get("table_end_inset_m", 0.35))

    stats, by_string = {}, defaultdict(list)
    for pid, p in panels.items():
        s = _sample(ortho, heat, alpha, p.quad(*inset))
        if s is None:
            continue
        stats[pid] = (float(np.median(s[0])), int(s[0].max()))
        by_string[p.string].append(stats[pid][0])

    out = []
    for pid, (_, vmax) in stats.items():
        p = panels[pid]
        base = median(by_string[p.string])
        if vmax - base < d["area_delta"]:
            continue
        vals, xs, ys = _sample(ortho, heat, alpha, p.quad(*inset))
        hot = vals >= base + d["hot_delta"]
        warm = vals >= base + d["area_delta"]  # mild but wide heating, e.g. a substring
        if hot.sum() < d["min_hot_px"] or vmax - base < d["min_contrast"]:
            # ponytail: no area test on table-end panels (ground bleed); strong hotspots there still pass
            if p.table_end or warm.mean() < d["area_min_frac"]:
                continue
            hot = warm
        hx, hy = ortho.to_world(xs[hot], ys[hot])
        peak = int(np.argmax(vals))
        px, py = ortho.to_world(xs[peak], ys[peak])
        out.append({
            "panel_id": pid, "legacy_id": p.legacy_id, "approve": "",
            "type": _classify(p, hx, hy, hot.sum() / len(vals)),
            "contrast": int(vmax - base), "hot_px": int(hot.sum()),
            "edge_m": round(p.edge_distance(px, py), 2),
            "hot_x": round(px, 2), "hot_y": round(py, 2),
            "quad": [[round(x, 3), round(y, 3)] for x, y in p.quad()],
        })
    return sorted(out, key=lambda r: -r["contrast"])


def preview(ortho: Ortho, panels: dict[str, Panel], row: dict, path: str, margin: float = 1.5) -> None:
    """Review crop: target panel orange, neighbours numbered in white, peak circled red."""
    p = panels[row["panel_id"]]
    q = p.quad()
    xs, ys = [c[0] for c in q], [c[1] for c in q]
    l, t = ortho.to_px(min(xs) - margin, max(ys) + margin)
    r, b = ortho.to_px(max(xs) + margin, min(ys) - margin)
    l, t, r, b = int(l), int(t), int(r), int(b)
    scale = 3
    im = ortho.img.crop((l, t, r, b)).convert("RGB").resize(((r - l) * scale, (b - t) * scale), Image.NEAREST)
    dr = ImageDraw.Draw(im)
    px = lambda x, y: tuple((v - o) * scale for v, o in zip(ortho.to_px(x, y), (l, t)))
    for n in (p.number - 1, p.number + 1):
        nb = next((o for o in panels.values() if o.string == p.string and o.number == n), None)
        if nb:
            nq = [px(*c) for c in nb.quad()]
            dr.polygon(nq, outline=(255, 255, 255))
            dr.text((sum(c[0] for c in nq) / 4, sum(c[1] for c in nq) / 4), str(n), fill=(255, 255, 255))
    dr.polygon([px(*c) for c in q], outline=(255, 140, 0), width=3)
    hx, hy = px(row["hot_x"], row["hot_y"])
    dr.ellipse([hx - 10, hy - 10, hx + 10, hy + 10], outline=(255, 30, 30), width=2)
    dr.text((6, 6), f"{row['panel_id']}  edge {row['edge_m']} m", fill=(255, 255, 0))
    im.save(path, quality=90)
