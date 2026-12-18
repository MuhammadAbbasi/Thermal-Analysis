"""Runs inside Metashape (Python 3.9), started headless by 'python -m pv_inspect cameras':

  metashape.exe -r metashape_job.py <psx> <crs> <points.json> <cameras.json>

Best aligned photo per feature and its pixel coords. First point = hotspot (kept nearest
the image centre, most nadir view), the rest = panel corners, all must be inside the frame.
Ground height comes from the mesh or tie points, so no Z is guessed (ellipsoid/geoid safe).
Same logic as the MCP tool project_points_to_cameras.
"""
import json
import math
import sys

import Metashape

SEARCH_RADIUS_M = 80.0


def ground_point(chunk, crs, x, y):
    T_inv = chunk.transform.matrix.inv()

    def internal(z):
        geo = Metashape.CoordinateSystem.transform(Metashape.Vector([x, y, z]), crs, chunk.crs)
        return T_inv.mulp(chunk.crs.unproject(geo))

    top, bottom = internal(10000.0), internal(-1000.0)
    for name in ("model", "tie_points"):
        surface = getattr(chunk, name, None)
        if surface is not None:
            hit = surface.pickPoint(top, bottom)
            if hit is not None:
                return hit
    raise RuntimeError("No mesh/tie point under (%s, %s)" % (x, y))


def cameras(chunk, crs, points_file, out_file):
    T = chunk.transform.matrix
    cams = []
    for cam in chunk.cameras:
        if cam.transform is None or not cam.enabled:
            continue
        c = Metashape.CoordinateSystem.transform(chunk.crs.project(T.mulp(cam.center)), chunk.crs, crs)
        cams.append((cam, c.x, c.y))
    out = {}
    for feat in json.load(open(points_file, encoding="utf-8")):
        x0, y0 = feat["points"][0]
        pts = [ground_point(chunk, crs, x, y) for x, y in feat["points"]]
        best = None
        for cam, cx, cy in cams:
            if math.hypot(cx - x0, cy - y0) > SEARCH_RADIUS_M:
                continue
            w, h = cam.sensor.width, cam.sensor.height
            px = [cam.project(p) for p in pts]
            if any(q is None or not (0 <= q.x < w and 0 <= q.y < h) for q in px):
                continue
            d = math.hypot(px[0].x - w / 2, px[0].y - h / 2)
            if best is None or d < best[0]:
                best = (d, cam, px)
        if best:
            d, cam, px = best
            out[feat["id"]] = {"camera": cam.label, "path": cam.photo.path, "size": [cam.sensor.width, cam.sensor.height],
                               "pixels": [[round(q.x, 2), round(q.y, 2)] for q in px], "center_dist_px": round(d, 1)}
    json.dump(out, open(out_file, "w", encoding="utf-8"), indent=1)


psx, crs, points_file, out_file = sys.argv[1:5]
doc = Metashape.Document()
doc.open(psx, read_only=True)
cameras(doc.chunk, Metashape.CoordinateSystem(crs), points_file, out_file)
print("metashape_job done")
