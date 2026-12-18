"""Pipeline dashboard API (page: /inspect): run pv_inspect steps and edit the review sheet from the browser.

GET   /inspect/status                                 site checks, per-area counts, current job
GET   /inspect/areas/{area}/rows                      review sheet (defects.csv) + located / delivered flags
PATCH /inspect/areas/{area}/rows/{panel_id}           set approve / confirm / type
GET   /inspect/areas/{area}/image/{preview|review}/{panel_id}
POST  /inspect/run                                    start one step: {command, area, panels, type}
GET   /inspect/job                                    current or last job with its log

Steps run as 'python -m pv_inspect ...' subprocesses, one at a time (AGENT.md anti-freeze rule).
"""
from __future__ import annotations

import csv
import glob
import json
import os
import subprocess
import sys
import threading
from typing import List, Literal, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.config import ROOT, SITE, SITE_PATH, site_path
from pv_inspect.__main__ import YES, area_dir, load, save

router = APIRouter(prefix="/inspect")

JOB: dict = {"command": None, "area": None, "running": False, "returncode": None, "log": []}
_start = threading.Lock()


def _wd(area: str) -> str:
    if area not in SITE["areas"]:
        raise HTTPException(404, f"Unknown area {area!r}")
    return site_path(area_dir(SITE, area))


def _delivered() -> set:
    path = site_path(os.path.join(SITE["output_dirs"][0], "hotspots_summary.csv"))
    return {r["Panel_ID"] for r in csv.DictReader(open(path, encoding="utf-8-sig"))} if os.path.exists(path) else set()


def _cameras(wd: str) -> dict:
    path = os.path.join(wd, "cameras.json")
    return json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}


def _previews(wd: str) -> dict:
    """detect names previews NNN_<PanelID>.jpg (NNN = rank); map them back by panel ID."""
    return {os.path.basename(p)[:-4].split("_", 1)[1]: p for p in glob.glob(os.path.join(wd, "previews", "*.jpg"))}


def _yes(v) -> bool:
    return (v or "").strip().lower() in YES


@router.get("/status")
def status():
    delivered = _delivered()
    areas = []
    for name, a in SITE["areas"].items():
        wd = site_path(area_dir(SITE, name))
        rows, cams = load(wd), _cameras(wd)
        ok = [r for r in rows if _yes(r.get("approve"))]
        areas.append({
            "name": name,
            "ortho": os.path.exists(site_path(a["ortho"])),
            "psx": os.path.exists(a["thermal_psx"]),
            "candidates": len(rows),
            "approved": len(ok),
            "located": sum(r["panel_id"] in cams for r in ok),
            "measured": sum(bool(r.get("max_c")) for r in ok),
            "confirmed": sum(_yes(r.get("confirm")) and bool(r.get("max_c")) for r in ok),
            "delivered": sum(r["panel_id"] in delivered for r in ok if _yes(r.get("confirm"))),
        })
    exists = lambda p: bool(p) and os.path.exists(site_path(p))
    checks = {
        "CAD (DXF)": exists(SITE["dxf"]),
        "Metashape": exists(SITE.get("metashape")),
        "DJI Thermal SDK": exists(SITE["thermal"].get("dji_irp")),
        "Delivery folder": exists(SITE["output_dirs"][0]),
        "Portal panel layer": exists(SITE["portal"]["panels"]),
    }
    return {"site": SITE["site"], "config": SITE_PATH, "checks": checks, "areas": areas,
            "delivered_total": len(delivered), "job": {k: v for k, v in JOB.items() if k != "log"}}


@router.get("/areas/{area}/rows")
def rows(area: str):
    wd = _wd(area)
    cams, prev, delivered = _cameras(wd), _previews(wd), _delivered()
    keep = ["panel_id", "legacy_id", "type", "note", "contrast", "edge_m", "max_c", "ref_c", "delta_c", "severity", "temp_method"]
    return [{**{k: r.get(k, "") for k in keep},
             "approve": _yes(r.get("approve")), "confirm": _yes(r.get("confirm")),
             "located": r["panel_id"] in cams, "camera": cams.get(r["panel_id"], {}).get("camera", ""),
             "preview": r["panel_id"] in prev,
             "review": os.path.exists(os.path.join(wd, "review", f"{r['panel_id']}.jpg")),
             "delivered": _yes(r.get("confirm")) and r["panel_id"] in delivered}
            for r in load(wd)]


class RowUpdate(BaseModel):
    approve: Optional[bool] = None
    confirm: Optional[bool] = None
    type: Optional[str] = None


@router.patch("/areas/{area}/rows/{panel_id}")
def update_row(area: str, panel_id: str, body: RowUpdate):
    wd = _wd(area)
    if JOB["running"] and JOB["area"] == area:
        raise HTTPException(409, f"'{JOB['command']}' is running on {area}; edit when it finishes")
    sheet = load(wd)
    r = next((r for r in sheet if r["panel_id"] == panel_id), None)
    if not r:
        raise HTTPException(404, f"{panel_id} not in the {area} review sheet")
    if body.confirm and not r.get("max_c"):
        raise HTTPException(400, "Measure the panel before confirming it")
    if body.approve is not None:
        r["approve"] = "y" if body.approve else ""
    if body.confirm is not None:
        r["confirm"] = "y" if body.confirm else ""
    if body.type is not None:
        r["type"] = body.type
    save(wd, sheet)
    return {"ok": True}


@router.get("/areas/{area}/image/{kind}/{panel_id}")
def image(area: str, kind: Literal["preview", "review"], panel_id: str):
    wd = _wd(area)
    path = _previews(wd).get(panel_id) if kind == "preview" else os.path.join(wd, "review", f"{panel_id}.jpg")
    if not path or panel_id not in {r["panel_id"] for r in load(wd)} or not os.path.exists(path):
        raise HTTPException(404, "No image yet")
    return FileResponse(path, headers={"Cache-Control": "no-cache"})


class RunRequest(BaseModel):
    command: Literal["detect", "add", "cameras", "measure", "deliver", "gis"]
    area: Optional[str] = None
    panels: List[str] = []
    type: str = ""


def _run(argv: list) -> None:
    env = {**os.environ, "PYTHONPATH": os.path.join(ROOT, "src"), "PYTHONIOENCODING": "utf-8"}
    try:
        p = subprocess.Popen([sys.executable, "-u", "-m", "pv_inspect", *argv], cwd=ROOT, env=env, text=True,
                             encoding="utf-8", errors="replace", stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        for line in p.stdout:
            JOB["log"].append(line.rstrip())
        JOB["returncode"] = p.wait()
    except Exception as e:  # never leave the dashboard stuck on "running"
        JOB["log"].append(f"Could not start: {e}")
        JOB["returncode"] = -1
    JOB["running"] = False


@router.post("/run", status_code=202)
def run(body: RunRequest):
    argv = [body.command, *body.panels, "--site", SITE_PATH]
    if body.command != "gis":
        _wd(body.area or "")
        argv += ["--area", body.area]
    if body.command == "add":
        if not body.panels:
            raise HTTPException(400, "Give at least one panel ID")
        argv += ["--type", body.type]
    with _start:
        if JOB["running"]:
            raise HTTPException(409, f"'{JOB['command']}' is still running; one step at a time")
        JOB.update(command=body.command, area=body.area, running=True, returncode=None, log=[])
    threading.Thread(target=_run, args=(argv,), daemon=True).start()
    return {"started": body.command}


@router.get("/job")
def job():
    return JOB
