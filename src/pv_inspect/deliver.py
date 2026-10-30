"""Deliverables: banner thermal crop, untouched RGB original, summary CSV, DXF hatch."""

from __future__ import annotations

import csv
import json
import os
import shutil

import ezdxf
from PIL import Image, ImageDraw, ImageFont

FONT = r"C:\Windows\Fonts\arialbd.ttf"
COLUMNS = ["Area", "Panel_ID", "Legacy_ID", "Severity", "Max_Temp_C", "Ambient_Temp_C", "Delta_T_C",
           "Thermal_Photo", "Visual_Photo", "Raw_T_Filename", "Raw_V_Filename", "UTM_X", "UTM_Y", "Defect_Type"]
APPID = "PV_INSPECT"


def banner(img: Image.Image, panel_id: str, max_c: float) -> Image.Image:
    """AGENT.md standard 2-line header: panel ID, max temperature."""
    h = 52
    out = Image.new("RGB", (img.width, img.height + h), (20, 22, 26))
    out.paste(img, (0, h))
    d = ImageDraw.Draw(out)
    d.line([(0, 0), (img.width, 0)], fill=(255, 140, 0), width=3)
    d.text((12, 7), panel_id, font=ImageFont.truetype(FONT, 15), fill=(255, 215, 60))
    d.text((12, 28), f"Max Temp: {max_c:.1f} °C", font=ImageFont.truetype(FONT, 14), fill=(255, 85, 60))
    return out


def thermal_card(row: dict, width: int = 320) -> Image.Image:
    """Crop the raw thermal frame around the panel, outline it, mark the hotspot, add the banner."""
    im = Image.open(row["t_path"]).convert("RGB")
    quad = json.loads(row["t_poly"])
    xs, ys = [p[0] for p in quad], [p[1] for p in quad]
    m = 0.8 * max(max(xs) - min(xs), max(ys) - min(ys))
    box = (max(0, int(min(xs) - m)), max(0, int(min(ys) - m)),
           min(im.width, int(max(xs) + m)), min(im.height, int(max(ys) + m)))
    s = width / (box[2] - box[0])
    crop = im.crop(box).resize((width, round((box[3] - box[1]) * s)), Image.LANCZOS)
    to = lambda x, y: ((x - box[0]) * s, (y - box[1]) * s)
    d = ImageDraw.Draw(crop)
    d.polygon([to(*p) for p in quad], outline=(255, 140, 0), width=3)
    hb = json.loads(row["t_hot_box"] or "[]")
    if row["type"].startswith("Cell") or not hb:
        x, y = to(*json.loads(row["t_hot_px"]))
        d.ellipse([x - 7, y - 7, x + 7, y + 7], outline=(255, 30, 30), width=2)
    else:  # substring / multi-cell: outline the whole heated region
        d.rectangle([*to(hb[0], hb[1]), *to(hb[2], hb[3])], outline=(255, 30, 30), width=2)
    return banner(crop, row["panel_id"], float(row["max_c"]))


def review_sheet(row: dict, path: str) -> None:
    """Confirmation image: final thermal card next to a thumbnail of the matched RGB photo (review only)."""
    card = thermal_card(row)
    sheet = card
    if row["v_path"]:
        v = Image.open(row["v_path"]).convert("RGB")
        v = v.resize((round(v.width * card.height / v.height), card.height), Image.LANCZOS)
        sheet = Image.new("RGB", (card.width + 8 + v.width, card.height), (20, 22, 26))
        sheet.paste(card, (0, 0))
        sheet.paste(v, (card.width + 8, 0))
    sheet.save(path, quality=90)


def _copy_verified(src: str, dst: str) -> None:
    shutil.copyfile(src, dst)
    if os.path.getsize(dst) != os.path.getsize(src):
        raise IOError(f"Copy size mismatch: {dst}")


def deliver(rows: list[dict], area: str, cfg: dict) -> list[str]:
    """Write deliverables for measured rows into every output dir; returns saved thermal names."""
    stems = lambda p: os.path.splitext(os.path.basename(p))[0]
    staging = os.path.join(cfg["work_dir"], "_card.jpg")
    summary, saved = [], []
    for r in rows:
        t_name = f"{stems(r['t_path'])}_{r['panel_id']}.jpg"
        v_name = f"{stems(r['v_path'])}_{r['panel_id']}.jpg" if r["v_path"] else "N/A"
        thermal_card(r).save(staging, quality=95)
        for out in cfg["output_dirs"]:
            os.makedirs(out, exist_ok=True)
            _copy_verified(staging, os.path.join(out, t_name))
            if r["v_path"]:
                _copy_verified(r["v_path"], os.path.join(out, v_name))  # RGB stays 100% original
        summary.append({
            "Area": area, "Panel_ID": r["panel_id"], "Legacy_ID": r["legacy_id"], "Severity": r["severity"],
            "Max_Temp_C": r["max_c"], "Ambient_Temp_C": r["ref_c"], "Delta_T_C": f"{float(r['delta_c']):+.1f}",
            "Thermal_Photo": t_name, "Visual_Photo": v_name, "Raw_T_Filename": os.path.basename(r["t_path"]),
            "Raw_V_Filename": os.path.basename(r["v_path"]) if r["v_path"] else "N/A",
            "UTM_X": r["hot_x"], "UTM_Y": r["hot_y"], "Defect_Type": r["type"],
        })
        saved.append(t_name)
    os.remove(staging)
    _upsert_csv(summary, cfg["output_dirs"])
    if cfg.get("dxf_out"):
        _upsert_dxf({r["panel_id"]: json.loads(r["quad"]) for r in rows}, cfg)
    return saved


def _upsert_csv(new: list[dict], dirs: list[str]) -> None:
    """Replace rows with the same Panel_ID, keep the rest; same content written to every dir."""
    path0 = os.path.join(dirs[0], "hotspots_summary.csv")
    old = list(csv.DictReader(open(path0, encoding="utf-8"))) if os.path.exists(path0) else []
    ids = {r["Panel_ID"] for r in new}
    rows = [r for r in old if r["Panel_ID"] not in ids] + new
    for d in dirs:
        with open(os.path.join(d, "hotspots_summary.csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, COLUMNS, extrasaction="ignore", restval="")
            w.writeheader()
            w.writerows(rows)


def _upsert_dxf(quads: dict[str, list], cfg: dict) -> None:
    """Hatch each defective panel on the hotspot layer of ``dxf_out`` (never the master DXF)."""
    path, layer = cfg["dxf_out"], cfg.get("hotspot_layer", "HOTSPOTS_TERMOGRAFIA")
    doc = ezdxf.readfile(path if os.path.exists(path) else cfg["dxf"])
    if APPID not in doc.appids:
        doc.appids.new(APPID)
    msp = doc.modelspace()
    for e in list(msp.query(f'HATCH LWPOLYLINE[layer=="{layer}"]')):
        if e.has_xdata(APPID) and e.get_xdata(APPID)[0].value in quads:
            msp.delete_entity(e)
    for pid, quad in quads.items():
        quad = [tuple(c) for c in quad]
        hatch = msp.add_hatch(color=30, dxfattribs={"layer": layer})
        hatch.rgb = (255, 128, 0)
        hatch.paths.add_polyline_path(quad, is_closed=True)
        line = msp.add_lwpolyline(quad, close=True, dxfattribs={"layer": layer, "color": 30, "const_width": 0.06})
        for e in (hatch, line):
            e.set_xdata(APPID, [(1000, pid)])
    doc.saveas(path)
