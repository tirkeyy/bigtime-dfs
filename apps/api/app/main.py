# apps/api/app/main.py

from __future__ import annotations
from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from typing import List, Dict, Any
import csv
import io
import time
import random

APP_VERSION = "0.1.9"

app = FastAPI(title="BigTime DFS API", version=APP_VERSION)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

SLATE: Dict[str, Any] = {
    "ok": False,
    "state_id": None,
    "players": [],
}

CONTESTS: Dict[str, Dict[str, Any]] = {
    "nfl_classic": {
        "name": "NFL — Classic",
        "salary_cap": 50000,
        "slots": {
            "QB": 1,
            "RB": 2,
            "WR": 3,
            "TE": 1,
            "FLEX": 1,
            "DST": 1,
        },
        "flex_eligible": {"RB", "WR", "TE"},
        "roster_size": 9,
    }
}

class BuildRequest(BaseModel):
    correlation: float = 0.6
    sim_diversity: float = 0.6
    ownership_fade: float = 0.2
    uniques: int = 0
    team_limit: int = 4
    stack_min: int = 0
    stack_max: int = 0
    count: int = 5
    contest: str = Field("nfl_classic", description="contest key e.g. nfl_classic")

def _now_state_id(prefix: str = "dk") -> str:
    return f"{prefix}_{time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime())}"

def _parse_salary(v: str) -> int:
    try:
        return int(str(v).replace("$", "").replace(",", "").strip())
    except Exception:
        return 0

def _parse_float(v: str, default: float = 0.0) -> float:
    try:
        return float(v)
    except Exception:
        return default

@app.get("/version")
def version():
    return {"version": APP_VERSION}

@app.get("/health")
def health():
    return {"ok": True}

@app.get("/slate")
def get_slate():
    return {
        "ok": SLATE["ok"],
        "state_id": SLATE["state_id"],
        "pool_size": len(SLATE["players"]),
    }

@app.post("/ingest-dk")
async def ingest_dk(file: UploadFile = File(...)):
    try:
        content = await file.read()
        text = content.decode("utf-8", errors="ignore")
        buf = io.StringIO(text)
        reader = csv.DictReader(buf)

        players = []
        for row in reader:
            name = (row.get("Name") or row.get("Player") or "").strip()
            pos = (row.get("Position") or row.get("Pos") or "").strip().upper()
            team = (row.get("TeamAbbrev") or row.get("Team") or "").strip().upper()
            salary = _parse_salary(row.get("Salary", "0"))
            proj = _parse_float(row.get("AvgPointsPerGame") or row.get("FPPG") or row.get("ProjPoints") or "", 0.0)
            if not name or not pos or salary <= 0:
                continue
            players.append({
                "name": name,
                "pos": pos,
                "team": team,
                "salary": salary,
                "proj": float(proj) if proj > 0 else 0.0,
                "raw": row,
            })

        if not players:
            raise HTTPException(status_code=422, detail="No valid players parsed from CSV")

        SLATE["ok"] = True
        SLATE["players"] = players
        SLATE["state_id"] = _now_state_id("dk")

        return {"ok": True, "pool_size": len(players), "state_id": SLATE["state_id"]}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"ingest failed: {e}")

@app.post("/build")
def build(req: BuildRequest):
    if not SLATE["ok"] or not SLATE["players"]:
        raise HTTPException(status_code=400, detail="Upload a DK players CSV to enable building.")

    contest_key = (req.contest or "nfl_classic").strip().lower()
    if contest_key not in CONTESTS:
        raise HTTPException(status_code=422, detail=f"Unknown contest '{contest_key}'")

    template = CONTESTS[contest_key]
    if contest_key == "nfl_classic":
        lineups = _build_nfl_classic(SLATE["players"], template, count=req.count, uniques=req.uniques, team_limit=req.team_limit)
    else:
        lineups = []

    return {
        "version": APP_VERSION,
        "contest": contest_key,
        "params": req.dict(),
        "state_id": SLATE["state_id"],
        "lineups": lineups,
    }

# ---------- optimizer (simple alpha) ----------
def _group_by_pos(pool: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    g: Dict[str, List[Dict[str, Any]]] = {}
    for p in pool:
        g.setdefault(p["pos"], []).append(p)
    for k in g.keys():
        g[k].sort(key=lambda x: (x["proj"], -x["salary"]), reverse=True)
    return g

def _valid_team_limit(names: List[Dict[str, Any]], team_limit: int) -> bool:
    if team_limit <= 0:
        return True
    counts: Dict[str, int] = {}
    for p in names:
        t = p["team"]
        if not t:
            continue
        counts[t] = counts.get(t, 0) + 1
        if counts[t] > team_limit:
            return False
    return True

def _build_nfl_classic(pool: List[Dict[str, Any]], template: Dict[str, Any], count: int = 5, uniques: int = 0, team_limit: int = 4) -> List[Dict[str, Any]]:
    cap = int(template["salary_cap"])
    slots = template["slots"]
    flex_eligible = set(template["flex_eligible"])
    roster_size = int(template["roster_size"])

    by_pos = _group_by_pos(pool)

    results: List[Dict[str, Any]] = []
    used_rosters: set[frozenset[str]] = set()

    TOP_K = 12
    attempt = 0
    max_attempts = 200
    while len(results) < count and attempt < max_attempts:
        attempt += 1

        roster: List[Dict[str, Any]] = []
        salary = 0

        # strict slots
        for pos, qty in slots.items():
            if pos == "FLEX":
                continue
            candidates = by_pos.get(pos, [])
            if not candidates:
                roster = []
                break
            picks = []
            tries = 0
            for _ in range(qty):
                ok_pick = None
                while tries < 50:
                    tries += 1
                    idx = min(random.randint(0, max(0, len(candidates) - 1)), TOP_K - 1) if len(candidates) >= TOP_K else random.randint(0, len(candidates) - 1)
                    cand = candidates[idx]
                    if cand in roster:
                        continue
                    if salary + cand["salary"] > cap:
                        continue
                    picks.append(cand)
                    roster.append(cand)
                    salary += cand["salary"]
                    ok_pick = cand
                    break
                if ok_pick is None:
                    roster = []
                    break
            if not roster:
                break
        if not roster:
            continue

        # FLEX
        if "FLEX" in slots:
            qty = int(slots["FLEX"])
            flex_pool = [p for p in pool if p["pos"] in flex_eligible and p not in roster]
            flex_pool.sort(key=lambda x: (x["proj"], -x["salary"]), reverse=True)
            if not flex_pool:
                continue
            for _ in range(qty):
                picked = None
                tries = 0
                while tries < 80 and flex_pool:
                    tries += 1
                    idx = min(random.randint(0, max(0, len(flex_pool) - 1)), TOP_K - 1) if len(flex_pool) >= TOP_K else random.randint(0, len(flex_pool) - 1)
                    cand = flex_pool[idx]
                    if cand in roster:
                        continue
                    if salary + cand["salary"] > cap:
                        cheaper = None
                        for j in range(min(len(flex_pool), TOP_K * 2)):
                            c2 = flex_pool[j]
                            if c2 in roster:
                                continue
                            if salary + c2["salary"] <= cap:
                                cheaper = c2
                                break
                        if cheaper is None:
                            roster = []
                            break
                        cand = cheaper
                    picked = cand
                    roster.append(cand)
                    salary += cand["salary"]
                    break
                if picked is None or not roster:
                    roster = []
                    break

        if not roster or len(roster) != roster_size:
            continue

        if not _valid_team_limit(roster, team_limit):
            continue

        nameset = frozenset(p["name"] for p in roster)
        if nameset in used_rosters:
            continue
        if uniques > 0:
            similar = False
            for prev in results:
                prev_set = frozenset(q["name"] for q in prev["_players"])
                overlap = len(nameset & prev_set)
                if overlap >= (roster_size - uniques):
                    similar = True
                    break
            if similar:
                continue

        total_proj = sum(p.get("proj", 0.0) or 0.0 for p in roster)

        # ---------- PACKAGING CHANGE (players as objects; metrics numeric) ----------
        line_players = [
            {
                "name": p["name"],
                "pos": p["pos"],
                "team": p["team"],
                "salary": int(p["salary"]),
                "proj": float(p.get("proj", 0.0) or 0.0),
            }
            for p in roster
        ]

        lineup = {
            "id": f"L{len(results)+1:03d}",
            "projection": round(float(total_proj), 2),
            "dup_risk": 0.0,     # numeric (0–1 or 0–100; UI multiplies/formatting takes it from here)
            "top1p_sim": 0.0,    # numeric
            "players": line_players,
            "_players": line_players,  # keep for internal uniqueness calc
        }
        results.append(lineup)
        used_rosters.add(nameset)
    # ------------------------------------------------------------------------------

    for L in results:
        L.pop("_players", None)
    return results
