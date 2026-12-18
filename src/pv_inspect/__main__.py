"""PV thermography inspection, one area at a time. Run from the repo root with PYTHONPATH=src.

  0. Export the thermal orthomosaic from the Metashape GUI (UTM 33N + .tfw world file), set areas.<area>.ortho.
  1. python -m pv_inspect detect  --site sites/mazara_a2a.json --area "Lotto 5"
  2. Review work/<area>/defects.csv + previews/: put y in "approve", fix "type" if needed.
     Missing defect?  python -m pv_inspect add --site ... --area ... TX3-INV12-STR10-Panel14
  3. python -m pv_inspect cameras --site ... --area ...   (headless Metashape: thermal photo per approved panel)
  4. python -m pv_inspect measure --site ... --area ...
  5. Open work/<area>/review/: each image = final thermal crop + matched RGB photo.
     Put y in "confirm" for true defects (leave empty / n for false positives).
  6. python -m pv_inspect deliver --site ... --area ...   (only confirmed rows are delivered)

  Portal panel layer (WGS84 GeoJSON of every CAD panel, written to portal.panels in the config):
     python -m pv_inspect gis --site sites/mazara_a2a.json [--dxf <path>]
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import subprocess

from pv_inspect import cad

FIELDS = ["approve", "confirm", "panel_id", "legacy_id", "type", "note", "contrast", "hot_px", "edge_m", "hot_x", "hot_y", "quad",
          "t_camera", "t_path", "v_path", "t_poly", "t_hot_px", "t_hot_box", "max_c", "ref_c", "delta_c", "severity", "temp_method"]
YES = {"y", "yes", "x", "1", "true", "si", "sì"}


def area_dir(cfg: dict, area: str) -> str:
    """work/<area slug>: per-area state (defects.csv, points.json, cameras.json, previews/, review/)."""
    return os.path.join(cfg["work_dir"], re.sub(r"\W+", "-", area.lower()).strip("-"))


def load(wd: str) -> list[dict]:
    path = os.path.join(wd, "defects.csv")
    return list(csv.DictReader(open(path, encoding="utf-8-sig"))) if os.path.exists(path) else []


def save(wd: str, rows: list[dict]) -> None:
    """defects.csv (review sheet) + points.json (MCP input: hotspot first, then the 4 panel corners)."""
    for r in rows:
        if isinstance(r["quad"], list):
            r["quad"] = json.dumps(r["quad"])
    with open(os.path.join(wd, "defects.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, FIELDS, extrasaction="ignore", restval="")
        w.writeheader()
        w.writerows(rows)
    pts = [{"id": r["panel_id"], "points": [[float(r["hot_x"]), float(r["hot_y"])]] + json.loads(r["quad"])}
           for r in rows]
    json.dump(pts, open(os.path.join(wd, "points.json"), "w"), indent=1)


def approved(rows: list[dict], col: str = "approve") -> list[dict]:
    return [r for r in rows if (r.get(col) or "").strip().lower() in YES]


def cmd_detect(cfg, area, wd, args):
    from pv_inspect.detect import Ortho, detect, preview
    ortho = Ortho(cfg["areas"][area]["ortho"])
    panels = cad.load_panels(cfg, ortho.extent)
    rows = load(wd)
    known = {r["panel_id"] for r in rows}
    found = detect(ortho, panels, cfg)
    warn = cfg["detect"].get("edge_warn_m", 0.15)
    os.makedirs(os.path.join(wd, "previews"), exist_ok=True)
    for i, r in enumerate(found, 1):
        if r["edge_m"] < warn:
            r["note"] = "CHECK: hotspot near panel border, verify panel number"
        preview(ortho, panels, r, os.path.join(wd, "previews", f"{i:03d}_{r['panel_id']}.jpg"))
    rows += [r for r in found if r["panel_id"] not in known]  # keep earlier review decisions
    save(wd, rows)
    print(f"{len(found)} candidates ({sum(r['panel_id'] not in known for r in found)} new) -> {wd}\\defects.csv")


def cmd_add(cfg, area, wd, args):
    panels = cad.load_panels(cfg)
    rows = load(wd)
    for text in args.panels:
        pid = cad.normalize_id(text)
        if pid not in panels:
            raise SystemExit(f"{pid} not found in the CAD")
        old = next((r for r in rows if r["panel_id"] == pid), None)
        if old:
            old["approve"] = "y"
            print(f"{pid} already in the sheet: approved")
            continue
        print(f"{pid} added and approved")
        q = panels[pid].quad()
        rows.append({"approve": "y", "panel_id": pid, "legacy_id": panels[pid].legacy_id, "note": "manual",
                     "type": args.type, "quad": q,
                     "hot_x": round(sum(c[0] for c in q) / 4, 2), "hot_y": round(sum(c[1] for c in q) / 4, 2)})
    save(wd, rows)


def _metashape(cfg, area, *files) -> None:
    """Run metashape_job.py headless in Metashape's own Python on the area's thermal project (read-only)."""
    exe, job = cfg.get("metashape", ""), os.path.join(os.path.dirname(__file__), "metashape_job.py")
    if not os.path.exists(exe):
        raise SystemExit(f"Metashape not found: {exe!r} (set 'metashape' in the site config)")
    r = subprocess.run([exe, "-r", job, cfg["areas"][area]["thermal_psx"], cfg["crs"], *files],
                       capture_output=True, text=True)
    if "metashape_job done" not in r.stdout:
        raise SystemExit(f"Metashape failed:\n" + "\n".join((r.stdout + r.stderr).strip().splitlines()[-15:]))


def cmd_cameras(cfg, area, wd, args):
    rows = approved(load(wd))
    if not rows:
        raise SystemExit("No approved rows: put y in 'approve' first")
    pts, out = os.path.join(wd, "_points.json"), os.path.join(wd, "cameras.json")
    feats = [f for f in json.load(open(os.path.join(wd, "points.json"))) if f["id"] in {r["panel_id"] for r in rows}]
    json.dump(feats, open(pts, "w"), indent=1)
    print(f"Locating {len(feats)} approved panels in the thermal photos (Metashape)...", flush=True)
    _metashape(cfg, area, os.path.abspath(pts), os.path.abspath(pts) + ".out")
    found = json.load(open(pts + ".out"))
    cams = json.load(open(out)) if os.path.exists(out) else {}
    cams.update(found)  # keep photos located by earlier runs
    json.dump(cams, open(out, "w"), indent=1)
    for f in (pts, pts + ".out"):
        os.remove(f)
    missing = [f["id"] for f in feats if f["id"] not in found]
    print(f"{len(found)} located -> {out}" + (f"; no photo covers: {', '.join(missing)}" if missing else ""))


def cmd_measure(cfg, area, wd, args):
    from pv_inspect import thermal
    from pv_inspect.deliver import review_sheet
    os.makedirs(os.path.join(wd, "review"), exist_ok=True)
    cams = json.load(open(os.path.join(wd, "cameras.json")))
    rows = load(wd)
    th = cfg["thermal"]
    for r in approved(rows):
        c = cams.get(r["panel_id"])
        if not c:
            print(f"  {r['panel_id']}: no thermal photo covers it (re-run project_points_to_cameras?)")
            continue
        m = thermal.measure(c["path"], c["pixels"], c["size"], th)
        r.update({k: json.dumps(v) if isinstance(v, list) else v for k, v in m.items()})
        r.update(t_camera=c["camera"], t_path=c["path"], t_poly=json.dumps(c["pixels"][1:5]),
                 v_path=thermal.find_visual(c["path"]) or "", severity=thermal.severity(m["delta_c"], cfg["severity_c"]))
        print(f"  {r['panel_id']}: max {m['max_c']} °C, ref {m['ref_c']} °C, dT {m['delta_c']:+} -> {r['severity']}"
              + ("" if r["v_path"] else "  [no RGB twin found]"))
        review_sheet(r, os.path.join(wd, "review", f"{r['panel_id']}.jpg"))
    save(wd, rows)
    print(f"Review images in {os.path.join(wd, 'review')} -> set confirm=y in defects.csv for true defects, then run deliver")


def cmd_deliver(cfg, area, wd, args):
    from pv_inspect.deliver import deliver
    measured = [r for r in approved(load(wd)) if r["max_c"]]
    rows = approved(measured, "confirm")
    if len(rows) < len(measured):
        print(f"  skipping {len(measured) - len(rows)} measured rows without confirm=y (false positives or not reviewed)")
    if not rows:
        return print("Nothing confirmed, nothing delivered.")
    for name in deliver(rows, area, cfg):
        print("  saved", name)
    print(f"{len(rows)} defects delivered to {cfg['output_dirs']}")


def cmd_gis(cfg, area, wd, args):
    from pyproj import Transformer
    to_ll = Transformer.from_crs(cfg["crs"].replace("::", ":"), "EPSG:4326", always_xy=True).transform
    feats = []
    for pid, p in sorted(cad.load_panels(cfg).items()):
        ring = [[round(v, 7) for v in to_ll(x, y)] for x, y in p.quad()]
        feats.append({"type": "Feature", "properties": {"panel_id": pid, "string": pid.rsplit("-", 1)[0]},
                      "geometry": {"type": "Polygon", "coordinates": [ring + ring[:1]]}})
    out = cfg["portal"]["panels"]
    json.dump({"type": "FeatureCollection", "features": feats}, open(out, "w"), separators=(",", ":"))
    print(f"{len(feats)} panels -> {out}")


def main() -> None:
    ap = argparse.ArgumentParser(prog="pv_inspect", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["detect", "add", "cameras", "measure", "deliver", "gis"])
    ap.add_argument("panels", nargs="*", help="panel IDs for 'add' (any spelling)")
    ap.add_argument("--site", required=True)
    ap.add_argument("--area", help="required by every command except gis")
    ap.add_argument("--type", default="", help="defect type for 'add'")
    ap.add_argument("--dxf", help="read the CAD from this DXF instead of the config's 'dxf' (gis)")
    args = ap.parse_args()
    cfg = json.load(open(args.site, encoding="utf-8"))
    if args.dxf:
        cfg["dxf"] = args.dxf
    if args.command == "gis":
        return cmd_gis(cfg, None, None, args)
    if args.area not in cfg["areas"]:
        raise SystemExit(f"Unknown area {args.area!r}; config has {list(cfg['areas'])}")
    wd = area_dir(cfg, args.area)
    os.makedirs(wd, exist_ok=True)
    globals()[f"cmd_{args.command}"](cfg, args.area, wd, args)


if __name__ == "__main__":
    main()
