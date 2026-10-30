"""Panel geometry from the plant CAD (PVcase DXF export).

Tracker blocks are named like ``1P25@...``/``1P50@...``/``1P75@...`` (1 portrait,
N modules). Block-local frame: table spans x in [-W, 0], y in [-L, 0]; modules are
stacked along -y. String labels (MTEXT on the stringing layer) sit on each
25-module section and give the string ID, e.g. ``TX3-INV12-STR10``.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

import ezdxf

ID_RE = re.compile(
    r"(?P<tx>[A-Z]+\d+)-INV(?P<inv>\d+)-STR(?:ING)?(?P<str>\d+)(?:-PANEL(?P<p>\d+))?",
    re.I,
)


def ids(string_label: str, panel: int) -> tuple[str, str]:
    """Return (standard, legacy) panel IDs: TX3-INV05-STR14-Panel01, TX3-INV5-String14-Panel01."""
    m = ID_RE.match(string_label)
    tx, inv, st = m["tx"].upper(), int(m["inv"]), int(m["str"])
    return (f"{tx}-INV{inv:02d}-STR{st:02d}-Panel{panel:02d}",
            f"{tx}-INV{inv}-String{st}-Panel{panel:02d}")


def normalize_id(text: str) -> str:
    """Any spelling (INV5/INV05, STR/String) -> standard panel ID."""
    m = ID_RE.search(text)
    if not m or not m["p"]:
        raise ValueError(f"Not a panel ID: {text!r}")
    return ids(m.group(0), int(m["p"]))[0]


@dataclass
class Panel:
    panel_id: str
    legacy_id: str
    string: str
    number: int
    matrix: object  # ezdxf Matrix44 of the tracker insert
    width: float
    y0: float  # block-local y of the panel edge nearer the block origin
    y1: float
    table_end: str = ""  # "y0"/"y1" if that edge is the open end of the tracker table

    def quad(self, inset_x: float = 0.0, inset_y: float = 0.0, end_inset: float = 0.0) -> list[tuple[float, float]]:
        """World XY corners [origin-side right, far right, far left, origin-side left].

        ``end_inset`` replaces ``inset_y`` on a table-end edge (warm ground bleeds in there).
        """
        sy = 1 if self.y1 > self.y0 else -1
        a = self.y0 + sy * (end_inset if self.table_end == "y0" else inset_y)
        b = self.y1 - sy * (end_inset if self.table_end == "y1" else inset_y)
        local = [(-inset_x, a), (-inset_x, b), (-self.width + inset_x, b), (-self.width + inset_x, a)]
        return [tuple(self.matrix.transform((x, y, 0)))[:2] for x, y in local]

    def edge_distance(self, x: float, y: float) -> float:
        """Distance (m) from a world point to the nearer panel end (border with the next panel)."""
        c = self.quad()
        return min(_line_dist((x, y), c[0], c[3]), _line_dist((x, y), c[1], c[2]))


def _line_dist(p, a, b) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    return abs(dx * (p[1] - a[1]) - dy * (p[0] - a[0])) / math.hypot(dx, dy)


def _block_size(block) -> tuple[float, float]:
    """Table (width, length) from the block's polyline outline."""
    xs, ys = [], []
    for e in block.query("POLYLINE LWPOLYLINE"):
        pts = [v.dxf.location for v in e.vertices] if e.dxftype() == "POLYLINE" else list(e.vertices_in_wcs())
        xs += [p[0] for p in pts]
        ys += [p[1] for p in pts]
    return -min(xs), -min(ys)


def load_panels(cfg: dict, extent: tuple[float, float, float, float] | None = None) -> dict[str, Panel]:
    """All panels keyed by standard ID. ``extent`` = (xmin, ymin, xmax, ymax) filters by table position.

    A string = the 25-module section of a tracker table that its label sits on.
    Panels are numbered 1..25 from north to south by world position (block rotation does not matter).
    """
    doc = ezdxf.readfile(cfg["dxf"])
    msp = doc.modelspace()
    labels = []
    for e in msp.query(f'MTEXT TEXT[layer=="{cfg["string_layer"]}"]'):
        text = e.plain_text() if e.dxftype() == "MTEXT" else e.dxf.text
        if ID_RE.match(text.strip()):
            labels.append((text.strip(), e.dxf.insert[0], e.dxf.insert[1]))

    per = cfg["panels_per_string"]
    block_re = re.compile(re.escape(cfg.get("tracker_block_prefix", "1P")) + r"(\d+)")
    sizes: dict[str, tuple[float, float]] = {}
    panels: dict[str, Panel] = {}

    for ins in msp.query("INSERT"):
        m = block_re.match(ins.dxf.name)
        if not m:
            continue
        n = int(m[1])
        if ins.dxf.name not in sizes:
            sizes[ins.dxf.name] = _block_size(doc.blocks[ins.dxf.name])
        width, length = sizes[ins.dxf.name]
        pitch = length / n  # ponytail: ignores 1.4 cm section gaps (<3 cm over 75 modules)
        mat = ins.matrix44()
        cx, cy, _ = mat.transform((-width / 2, -length / 2, 0))
        if extent and not (extent[0] <= cx <= extent[2] and extent[1] <= cy <= extent[3]):
            continue
        inv = mat.copy()
        inv.inverse()
        for label, lx, ly in labels:
            if math.hypot(lx - cx, ly - cy) > length / 2 + width:
                continue
            u, v, _ = inv.transform((lx, ly, 0))  # label in table-local coords
            if not (-width <= u <= 0 and -length <= v <= 0):
                continue  # label is not on this table
            s = min(int(-v // (per * pitch)), n // per - 1)  # section under the label
            mods = [-(s * per + k) * pitch for k in range(per)]  # module edges nearer the origin
            mods.sort(key=lambda y0: -mat.transform((-width / 2, y0 - pitch / 2, 0))[1])  # north first
            for p, y0 in enumerate(mods, 1):
                std, legacy = ids(label, p)
                end = "y0" if y0 == 0 else "y1" if abs(y0 - pitch + length) < 1e-6 else ""
                panels[std] = Panel(std, legacy, label, p, mat, width, y0, y0 - pitch, end)
    return panels


if __name__ == "__main__":
    assert ids("TX3-INV2-STR7", 4) == ("TX3-INV02-STR07-Panel04", "TX3-INV2-String7-Panel04")
    assert normalize_id("TX3-INV5-String14-Panel01") == "TX3-INV05-STR14-Panel01"
    assert normalize_id("DJI_x_T_TX3-INV12-STR10-Panel14.jpg") == "TX3-INV12-STR10-Panel14"
    print("cad ok")
