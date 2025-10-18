from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from typing import List, Dict, Any, Optional
from datetime import datetime, timezone
import csv, io, os, random, math

API_VERSION = "0.2.0-dev"

app = FastAPI(title="BigTime DFS API", version=API_VERSION)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ----------------- State -----------------
os.makedirs("data", exist_ok=True)
SLATE: Dict[str, Any] = {"ok": False, "players": [], "state_id": None}

# ----------------- Models -----------------
class BuildRequest(BaseModel):
    correlation: float = 0.6
    sim_diversity: float = 0.6
    ownership_fade: float = 0.2
    uniques: int = 0
    team_limit: int = 4
    stack_min: int = 0
    stack_max: int = 0
    count: int = 5
    contest: str = Field("nfl_classic")
    seed: Optional[int] = None

class LineupOut(BaseModel):
    id: str
    projection: float
    dup_risk: Optional[float] = None
    players: List[Dict[str, Any]]

# ----------------- Utils -----------------
def _parse_salary(v: str) -> int:
    try:
        return int(str(v).replace("$", "").replace(",", ""))
    except:
        return 0

def _parse_float(v: str) -> float:
    try:
        return float(v)
    except:
        return 0.0

def _salary_to_own_pct(salary: int) -> float:
    if salary <= 0: return 0.02
    x = (salary - 5000) / 2000.0
    sig = 1 / (1 + math.exp(-x))
    return 0.02 + 0.28 * sig  # ~2%..30%

def _position_ok_for_flex(pos: str) -> bool:
    return pos in ("RB","WR","TE")

# ----------------- Meta -----------------
@app.get("/health")
def health(): return {"ok": True}

@app.get("/version")
def version(): return {"version": API_VERSION}

@app.get("/slate")
def get_slate():
    return {"ok": SLATE["ok"], "pool_size": len(SLATE.get("players", [])), "state_id": SLATE.get("state_id")}

# ----------------- Ingest DK CSV (robust headers) -----------------
@app.post("/ingest-dk")
async def ingest_dk(file: UploadFile = File(...)):
    try:
        raw = await file.read()
        text = raw.decode("utf-8", errors="ignore")
        reader = csv.DictReader(io.StringIO(text))
        headers = {h.strip(): h for h in (reader.fieldnames or [])}

        def col(*names: str) -> Optional[str]:
            for n in names:
                if n in headers: return headers[n]
            return None

        name_col = col("Name")
        pos_col  = col("Position","Roster Position")
        team_col = col("Team","TeamAbbrev")
        sal_col  = col("Salary")
        proj_col = col("FPPG","AvgPointsPerGame","Proj")

        if not (name_col and pos_col and team_col and sal_col):
            raise HTTPException(
                status_code=422,
                detail="CSV missing required columns (need Name, Salary, and either Position/Roster Position and Team/TeamAbbrev)"
            )

        players: List[Dict[str,Any]] = []
        for row in reader:
            name = (row.get(name_col) or "").strip()
            pos  = (row.get(pos_col) or "").strip().split("/")[0]
            team = (row.get(team_col) or "").strip()
            salary = _parse_salary(row.get(sal_col) or "0")
            proj = _parse_float(row.get(proj_col) or "0") if proj_col else 0.0
            if not name or not pos or salary <= 0:
                continue
            players.append({"name": name, "pos": pos, "team": team, "salary": salary, "proj": proj})

        if not players:
            raise HTTPException(status_code=422, detail="No valid players parsed from CSV")

        SLATE["ok"] = True
        SLATE["players"] = players
        SLATE["state_id"] = datetime.now(timezone.utc).isoformat()
        return {"ok": True, "pool_size": len(players), "state_id": SLATE["state_id"]}

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"ingest failed: {e}")

# ----------------- NFL Classic builder -----------------
ROSTER_SLOTS = ["QB","RB","RB","WR","WR","WR","TE","FLEX","DST"]
SALARY_CAP = 50000

def _stack_bonus(p: Dict[str,Any], chosen: List[Dict[str,Any]], corr: float) -> float:
    if corr <= 0 or not chosen: return 0.0
    bonus = 0.0
    ppos, pteam = p["pos"], p["team"]
    qbs = [c for c in chosen if c["pos"]=="QB"]
    wrte = [c for c in chosen if c["pos"] in ("WR","TE")]
    dsts = [c for c in chosen if c["pos"]=="DST"]
    rbs  = [c for c in chosen if c["pos"]=="RB"]
    if ppos in ("WR","TE") and any(q["team"]==pteam for q in qbs): bonus += 2.0*corr
    if ppos=="QB" and any(w["team"]==pteam for w in wrte):        bonus += 2.0*corr
    if ppos=="RB" and any(d["team"]==pteam for d in dsts):        bonus += 0.6*corr
    if ppos=="DST" and any(r["team"]==pteam for r in rbs):        bonus += 0.6*corr
    return bonus

def _exposure_penalty(p: Dict[str,Any], exposures: Dict[str,int], lineup_idx:int, sim_div: float) -> float:
    # Heavier push off repeats: scales with how often we've used the player AND their projection.
    if lineup_idx <= 0 or sim_div <= 0: return 0.0
    used = exposures.get(p["name"], 0)
    if used == 0: return 0.0
    share = used / (lineup_idx)             # 0..1
    mag = (0.5 + 3.0*sim_div) * share       # 0..~3.5
    return -mag * (0.6 + 0.07*float(p["proj"]))  # ~ -1..-6 pts typical

def _valid_team_limit(chosen: List[Dict[str,Any]], team_limit:int) -> bool:
    if team_limit <= 0: return True
    counts: Dict[str,int] = {}
    for p in chosen:
        t = p["team"]
        counts[t] = counts.get(t,0) + 1
        if counts[t] > team_limit: return False
    return True

def _meets_uniques(chosen: List[Dict[str,Any]], prev: List[List[Dict[str,Any]]], req:int) -> bool:
    if req <= 0 or not prev: return True
    cset = {p["name"] for p in chosen}
    for o in prev:
        oset = {p["name"] for p in o}
        # number of different players (order/slot agnostic)
        diff = len(cset.symmetric_difference(oset)) // 2
        if diff < req: return False
    return True

def _stack_count(chosen: List[Dict[str,Any]]) -> int:
    by_team: Dict[str,int] = {}
    for p in chosen: by_team[p["team"]] = by_team.get(p["team"],0)+1
    return max(by_team.values() or [0])

def _min_salary_map(pool: List[Dict[str,Any]]) -> Dict[str,int]:
    m: Dict[str,int] = {}
    for pos in ("QB","RB","WR","TE","DST"):
        cands = [int(p["salary"]) for p in pool if p["pos"]==pos]
        m[pos] = min(cands) if cands else 0
    m["FLEX"] = min([m.get("RB",10**9), m.get("WR",10**9), m.get("TE",10**9)]) or 0
    return m

def _min_remaining_cost(slot_index: int, slot_min: Dict[str,int]) -> int:
    remaining = ROSTER_SLOTS[slot_index+1:]
    return sum(slot_min.get(s, 0) for s in remaining)

def _uniques_from_div(sim_div: float) -> int:
    # Encourage differences when user doesn't set uniques
    if sim_div < 0.35: return 0
    if sim_div < 0.65: return 1
    if sim_div < 0.85: return 2
    return 3

def build_nfl_classic(
    players: List[Dict[str,Any]],
    *,
    correlation: float,
    sim_diversity: float,
    ownership_fade: float,
    uniques: int,
    team_limit: int,
    stack_min: int,
    stack_max: int,
    count: int,
    rng: random.Random,
) -> List[LineupOut]:

    pool = []
    for p in players:
        q = dict(p)
        q["own"] = _salary_to_own_pct(int(p["salary"]))
        pool.append(q)

    slot_min = _min_salary_map(pool)

    # scoring
    def score(p: Dict[str,Any], chosen: List[Dict[str,Any]], li:int, exposures:Dict[str,int]) -> float:
        base = float(p["proj"])
        base *= (1.0 - ownership_fade * p["own"])
        base += _stack_bonus(p, chosen, correlation)
        # strong jitter to spread choices when sim_diversity high
        if sim_diversity > 0:
            base += rng.uniform(-3.5, 3.5) * sim_diversity
            base += _exposure_penalty(p, exposures, li, sim_diversity)
        return base

    by_pos: Dict[str,List[Dict[str,Any]]] = {}
    for p in pool:
        by_pos.setdefault(p["pos"], []).append(p)
    for pos in by_pos:
        by_pos[pos].sort(key=lambda x: float(x["proj"]), reverse=True)

    out: List[List[Dict[str,Any]]] = []
    exposures: Dict[str,int] = {}

    # dynamic uniques if user left it at 0
    demand_uniques = max(0, int(uniques))
    if int(uniques) == 0:
        demand_uniques = _uniques_from_div(sim_diversity)

    for li in range(count):
        chosen: List[Dict[str,Any]] = []
        salary_used = 0

        def try_add(cand: List[Dict[str,Any]], slot: str, slot_idx:int) -> bool:
            nonlocal chosen, salary_used
            best = None
            rem_min = _min_remaining_cost(slot_idx, slot_min)
            for p in cand:
                if any(c["name"]==p["name"] for c in chosen):
                    continue
                if slot=="FLEX" and not _position_ok_for_flex(p["pos"]):
                    continue
                s = int(p["salary"])
                if salary_used + s > SALARY_CAP:
                    continue
                if salary_used + s + rem_min > SALARY_CAP:
                    continue
                tmp = chosen + [p]
                if not _valid_team_limit(tmp, team_limit):
                    continue
                sc = score(p, chosen, li, exposures)
                if best is None or sc > best[0]:
                    best = (sc, p)
            if best is None: return False
            chosen.append(best[1]); salary_used += int(best[1]["salary"])
            return True

        for slot_idx, slot in enumerate(ROSTER_SLOTS):
            cand = [p for p in pool if _position_ok_for_flex(p["pos"])] if slot=="FLEX" else by_pos.get(slot, [])
            # sort candidates by score each time (depends on chosen)
            cand = sorted(cand, key=lambda p: score(p, chosen, li, exposures), reverse=True)
            if not try_add(cand, slot, slot_idx):
                # give it one more shot with the full pool scored
                alt = sorted(pool, key=lambda p: score(p, chosen, li, exposures), reverse=True)
                if not try_add(alt, slot, slot_idx):
                    chosen = []
                    break

        if not chosen: 
            continue
        if salary_used > SALARY_CAP:
            continue

        # enforce uniques vs previous lineups
        if not _meets_uniques(chosen, out, demand_uniques):
            retry = 40
            # kick out the least valuable player and refill until unique constraint satisfied
            while retry > 0 and not _meets_uniques(chosen, out, demand_uniques):
                retry -= 1
                # remove the lowest marginal scorer relative to their raw proj to shake things up
                worst_idx = min(range(len(chosen)), key=lambda i: (chosen[i]["proj"]))
                removed = chosen.pop(worst_idx)
                salary_used = sum(int(c["salary"]) for c in chosen)
                slot_idx = len(chosen)
                slot = "FLEX" if slot_idx>=8 else ROSTER_SLOTS[slot_idx]
                cand = sorted(pool, key=lambda p: score(p, chosen, li, exposures), reverse=True)
                # avoid reusing the same player we just removed
                cand = [p for p in cand if p["name"] != removed["name"]]
                if not try_add(cand, slot, slot_idx):
                    break

            if not _meets_uniques(chosen, out, demand_uniques):
                # still failed; skip this lineup
                continue

        scount = _stack_count(chosen)
        if (stack_min and scount < stack_min) or (stack_max and scount > stack_max):
            continue

        out.append(chosen)
        for p in chosen:
            exposures[p["name"]] = exposures.get(p["name"],0)+1

    if not out:
        raise HTTPException(
            status_code=422,
            detail="No feasible lineup with current settings. Try lowering uniques/stack_min, raising team_limit, or reducing ownership fade/diversity."
        )

    lineups: List[LineupOut] = []
    for i,L in enumerate(out, start=1):
        proj = sum(float(p["proj"]) for p in L)
        lineups.append(LineupOut(
            id=f"L{i:03d}",
            projection=round(proj,2),
            dup_risk=None,
            players=[{"name":p["name"],"pos":p["pos"],"team":p["team"],"salary":int(p["salary"]),"proj":float(p["proj"])} for p in L]
        ))
    return lineups

# ----------------- /build -----------------
@app.post("/build")
def build(req: BuildRequest):
    if not SLATE["ok"] or not SLATE["players"]:
        raise HTTPException(status_code=400, detail="Upload a DK players CSV to enable building.")
    if (req.contest or "nfl_classic").strip().lower() != "nfl_classic":
        raise HTTPException(status_code=422, detail="Unknown contest")

    rng = random.Random(req.seed if req.seed is not None else 1337)
    lineups = build_nfl_classic(
        SLATE["players"],
        correlation=max(0.0,min(1.0,req.correlation)),
        sim_diversity=max(0.0,min(1.0,req.sim_diversity)),
        ownership_fade=max(0.0,min(1.0,req.ownership_fade)),
        uniques=max(0,int(req.uniques)),
        team_limit=max(0,int(req.team_limit)),
        stack_min=max(0,int(req.stack_min)),
        stack_max=max(0,int(req.stack_max)),
        count=max(1,int(req.count)),
        rng=rng,
    )
    return {
        "ok": True,
        "version": API_VERSION,
        "contest": "nfl_classic",
        "params": req.dict(),
        "state_id": SLATE["state_id"],
        "lineups": [l.dict() for l in lineups]
    }
