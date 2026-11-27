"""Mosaic plans received from the ASIAIR mosaic planner (its "send file", format asiair-plan-sender v1).

The planner is the only planner. Its send file carries, per plan: a name, the panels (name, RA, Dec in
J2000 degrees) and exposure lines; and the rig's name, focal length and field of view. This rig uses:
  - the panels, in the planner's order
  - the FIRST Light exposure line (exposure seconds x count per panel): a DSLR shoots one sub length per run;
    any other lines are reported as ignored. Gain and binning don't apply to a DSLR.
  - the rig's field of view, to warn when a plan was made for a different lens.
  - the camera angle the panels were laid out for (plans[].angle, else rig.angle; ASIAIR convention), so
    pointing can warn when the camera is turned differently. Both fields are optional (added Nov 2026).
Plans are stored on the Pi with each panel's progress, so a mosaic can carry on over several nights.
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from pathlib import Path

# Settings, plans and logs live here, apart from the code (so updating the code never touches them)
DATA_DIR = Path(os.environ.get("RIG_DATA", Path.home() / "star-tracker-controller-data"))
PLANS_PATH = Path(os.environ.get("RIG_PLANS", DATA_DIR / "plans.json"))
FORMAT, VERSION = "asiair-plan-sender", 1


class PlanError(ValueError):
    pass


def parse_send_file(data: dict, rig_fov_width_deg: float | None = None):
    """Validate a send file and turn it into rig plans. Returns (plans, warnings)."""
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise PlanError("Not a planner send file (expected format asiair-plan-sender)")
    if data.get("version") != VERSION:
        raise PlanError(f"Send file version {data.get('version')} isn't supported (this rig reads version {VERSION})")
    plans_in = data.get("plans")
    if not isinstance(plans_in, list) or not plans_in:
        raise PlanError("The send file has no plans")
    warnings = []
    rig = data.get("rig") or {}
    fov = (rig.get("fov") or {}).get("width") if isinstance(rig.get("fov"), dict) else None
    if fov and rig_fov_width_deg and abs(fov - rig_fov_width_deg) / rig_fov_width_deg > 0.10:
        warnings.append(f"The plan was made for a {fov:.1f} deg wide field, but this rig is set to "
                        f"{rig_fov_width_deg:.1f} deg (check the lens and focal length setting)")
    def angle_of(v):
        try:
            a = float(v)
        except (TypeError, ValueError):
            return None
        return a % 360 if -360 <= a <= 720 else None

    rig_angle = angle_of(rig.get("angle"))
    out = []
    for p in plans_in:
        name = str(p.get("name") or "Plan").strip()[:80]
        panels = []
        for t in p.get("targets") or []:
            try:
                ra, dec = float(t["ra"]), float(t["dec"])
            except (KeyError, TypeError, ValueError):
                raise PlanError(f"{name}: a panel has no valid RA/Dec")
            if not (0 <= ra < 360.0001 and -90 <= dec <= 90):
                raise PlanError(f"{name}: panel {t.get('name')} has RA/Dec out of range")
            panels.append({"name": str(t.get("name") or f"Panel {len(panels) + 1}")[:80],
                           "ra": ra % 360, "dec": dec, "frames": 0, "done": False})
        if not panels:
            raise PlanError(f"{name}: no panels")
        lights = [e for e in (p.get("exposures") or []) if e.get("type", "Light") == "Light"
                  and float(e.get("exposure") or 0) > 0 and int(e.get("count") or 0) > 0]
        exposure = None
        if lights:
            exposure = {"exposure": float(lights[0]["exposure"]), "count": int(lights[0]["count"])}
            if len(lights) > 1:
                warnings.append(f"{name}: using the first exposure line ({exposure['count']} x "
                                f"{exposure['exposure']:g} s); {len(lights) - 1} other line(s) ignored")
        else:
            warnings.append(f"{name}: no Light exposure line; the rig's own sub length and count will be used")
        out.append({"id": uuid.uuid4().hex[:8], "name": name, "received": time.strftime("%Y-%m-%d %H:%M"),
                    "rig": rig.get("name"), "exposure": exposure, "panels": panels,
                    "angle": angle_of(p.get("angle")) if angle_of(p.get("angle")) is not None else rig_angle})
    return out, warnings


class PlanStore:
    def __init__(self, path: Path = PLANS_PATH):
        self.path = Path(path)
        self._lock = threading.Lock()
        self.plans: list = []
        self.active: str | None = None
        self._load()

    def _load(self):
        try:
            data = json.loads(self.path.read_text())
            self.plans = data.get("plans", [])
            self.active = data.get("active")
        except FileNotFoundError:
            pass
        except Exception as e:
            print("plans file unreadable, starting empty:", e)

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"plans": self.plans, "active": self.active}, indent=1))
        tmp.replace(self.path)

    def add(self, new_plans: list):
        """Store plans; a plan with the same name replaces the old one (progress kept for panels that
        are still at the same place)."""
        with self._lock:
            for p in new_plans:
                old = next((q for q in self.plans if q["name"] == p["name"]), None)
                if old:
                    by_name = {x["name"]: x for x in old["panels"]}
                    for panel in p["panels"]:
                        o = by_name.get(panel["name"])
                        if o and abs(o["ra"] - panel["ra"]) < 1e-4 and abs(o["dec"] - panel["dec"]) < 1e-4:
                            panel["frames"], panel["done"] = o["frames"], o["done"]
                    p["id"] = old["id"]
                    self.plans[self.plans.index(old)] = p
                else:
                    self.plans.append(p)
            self.active = new_plans[-1]["id"]
            self._save()

    def get(self, plan_id: str | None = None):
        pid = plan_id or self.active
        return next((p for p in self.plans if p["id"] == pid), None)

    def select(self, plan_id: str):
        with self._lock:
            if not self.get(plan_id):
                raise PlanError("No such plan")
            self.active = plan_id
            self._save()

    def delete(self, plan_id: str):
        with self._lock:
            self.plans = [p for p in self.plans if p["id"] != plan_id]
            if self.active == plan_id:
                self.active = self.plans[-1]["id"] if self.plans else None
            self._save()

    def record(self, plan_id: str, index: int, frames: int, done: bool | None = None):
        with self._lock:
            p = self.get(plan_id)
            if not p or not 0 <= index < len(p["panels"]):
                return
            panel = p["panels"][index]
            panel["frames"] += frames
            if done is not None:
                panel["done"] = done
            self._save()

    def summary(self) -> dict:
        p = self.get()
        return {
            "plans": [{"id": q["id"], "name": q["name"], "panels": len(q["panels"]),
                       "done": sum(1 for x in q["panels"] if x["done"])} for q in self.plans],
            "active": p,
        }
