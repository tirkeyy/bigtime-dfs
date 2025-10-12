import csv
import io
import math
import random
import time
from typing import Any, Dict, List, Optional, Tuple

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

API_VERSION = "0.1.9"

app = FastAPI(title="BigTime DFS API")

# CORS – UI talks to http://localhost:3000
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# -----------------------
# In-memory “database”
# -----------------------
SLATE: List[Dict[str, Any]] = []
SLATE_META: Dict[str, Any] = {}
LAST_CONTEST_KEY = "nfl_classic"  # default until UI sends something else


# -----------------------
# Contest templates
# -----------------------
CONTESTS: Dict[str, Dict[str, Any]] = {
    # NFL — Classic (DK main slate)
    "nfl_classic": {
        "sport": "NFL",
        "cap": 50000,
        # slots are roster positions (not the player's position) DK-style
        "slots": ["QB", "RB", "RB", "WR", "WR", "WR", "TE", "FLEX", "DST"],
        # Which player POS can fill each slot
        "slot_rules": {
            "QB": {"QB"},
            "RB": {"RB"},
            "WR": {"WR"},
            "TE": {"TE"},
            "DST": {"DST"},
            "FLEX": {"RB", "WR", "TE"},
        },
        # Use this when we need a baseline projection fallback from salary
        "proj_slope": 0.006,  # ~ 24 pts at $8k, ~ 18 pts at $6k, small bias
        "proj_base": 2.0,
        # Disqualify clearly out/suspended early
        "bad_status": {"O", "IR", "D", "SUS", "NA"},
    },
}

# --------------------------------
# Request / Response models
# --------------------------------
class BuildRequest(BaseModel):
    # knobs (same as UI)
    correlation: float = Field(0.6, ge=0.0, le=1.0)
    sim_diversity: float = Field(0.6, ge=0.0, le=1.0)
    ownership_fade: float = Field(0.2, ge=0.0, le=1.0)
    uniques: int = Field(0, ge=0)
    max_from_team: int = Field(8, ge=1, le=10)
    stack_min: int = Field(0, ge=0)
    stack_max: int = Field(0, ge=0)
    count: int = Field(5, ge=1, le=200)
    contest: str = Field("nfl_classic", description="contest key, e.g. nfl_classic")


class Player(BaseModel):
    id: str
    name: str
    pos: str
    team: str
    salary: int
    proj: float
    status: str = ""


class Lineup(BaseModel):
    id: str
    projection: float
    salary: int
    dup_risk: int
    top1p_sim: float
    players: List[Player]


class BuildResponse(BaseModel):
    version: str
    contest: str
    params: Dict[str, Any]
    pool_size: int
    notes: List[str]
    lineups: List[Lineup]


# -----------------------
# Utilities
# -----------------------
def _to_int(val: str) -> int:
    if val is None:
        return 0
    s = str(val).replace("$", "").replace(",", "").strip()
    return int(s) if s.isdigit() else int(float(s)) if s else 0


def _to_float(val: str) -> float:
    if val is None:
        return 0.0
    s = str(val).strip().replace("%", "")
    try:
        return float(s)
    except Exception:
        return 0.0


def _split_positions(value: str) -> List[str]:
    if not value:
        return []
    # DK shows "QB/RB/WR/TE" for roster eligibilities sometimes; we want the primary player POS as well
    return [p.strip().upper() for p in value.replace(" ", "").split("/") if p.strip()]


def _primary_pos(row: Dict[str, str]) -> str:
    # Player's main position can be in "Position" or (less ideal) the first of "Roster Position"
    p = (row.get("Position") or row.get("Position*") or "").strip().upper()
    if p:
        return p
    elig = _split_positions(row.get("Roster Position", ""))
    return elig[0] if elig else ""


def _player_status(row: Dict[str, str]) -> str:
    # DK headers vary by sport/season
    for k in ("Injury Indicator", "Status", "Injury Status", "Injury"):
        v = (row.get(k) or "").strip().upper()
        if v:
            return v
    return ""


def _player_team(row: Dict[str, str]) -> str:
    return (row.get("TeamAbbrev") or row.get("Team") or "").strip().upper()


def _player_name(row: Dict[str, str]) -> str:
    # Prefer simple "Name"; DK also has "Name + ID"
    n = (row.get("Name") or "").strip()
    if n:
        return n
    n_plus = (row.get("Name + ID") or "").strip()
    if n_plus and " (" in n_plus:
        return n_plus.split(" (", 1)[0].strip()
    return n_plus or "Unknown"


def _player_id(row: Dict[str, str]) -> str:
    # DK has "ID" as pure numeric; fall back to suffix of "Name + ID"
    pid = (row.get("ID") or "").strip()
    if pid:
        return pid
    n_plus = (row.get("Name + ID") or "").strip()
    if n_plus.endswith(")"):
        try:
            inside = n_plus.rsplit("(", 1)[1][:-1]
            return inside
        except Exception:
            pass
    return f"U{abs(hash(str(row)))%1_000_000}"


def _player_proj(row: Dict[str, str], contest_key: str) -> float:
    # Sources: AvgPointsPerGame / FPPG / Proj
    for k in ("AvgPointsPerGame", "FPPG", "Proj", "Projection"):
        v = _to_float(row.get(k, ""))
        if v > 0:
            return v
    # Fallback from salary (ensures studs aren't 0 when DK omits FPPG early season)
    salary = _to_int(row.get("Salary", "0"))
    meta = CONTESTS.get(contest_key, {})
    base = float(meta.get("proj_base", 2.0))
    slope = float(meta.get("proj_slope", 0.006))
    return round(base + slope * salary, 2)


def _salary_cap(contest_key: str) -> int:
    meta = CONTESTS.get(contest_key, {})
    return int(meta.get("cap", 50000))


def _slot_can_take(slot: str, pos: str, contest_key: str) -> bool:
    rules = CONTESTS[contest_key]["slot_rules"]
    return pos.upper() in rules[slot]


def _is_bad_status(status: str, contest_key: str) -> bool:
    if not status:
        return False
    bad = CONTESTS[contest_key].get("bad_status", set())
    return status.upper() in bad


# -----------------------
# Ingest DK CSV
# -----------------------
@app.post("/ingest-dk")
async def ingest_dk(file: UploadFile = File(...)) -> Dict[str, Any]:
    global SLATE, SLATE_META
    content = await file.read()
    text = content.decode("utf-8", errors="ignore")
    reader = csv.DictReader(io.StringIO(text))

    # Which contest we’re preparing for most likely (keep last used)
    contest_key = LAST_CONTEST_KEY

    pool: List[Dict[str, Any]] = []
    for row in reader:
        name = _player_name(row)
        pid = _player_id(row)
        pos = _primary_pos(row)
        team = _player_team(row)
        salary = _to_int(row.get("Salary", "0"))
        proj = _player_proj(row, contest_key)
        status = _player_status(row)

        if not pos or not team or salary <= 0:
            continue  # malformed rows out

        # Drop clearly out/suspended
        if _is_bad_status(status, contest_key):
            continue

        pool.append(
            {
                "id": pid,
                "name": name,
                "pos": pos,
                "team": team,
                "salary": salary,
                "proj": proj,
                "status": status,
                # Roster eligibility (e.g. “RB/WR/TE”); default to primary
                "elig": set(_split_positions(row.get("Roster Position", ""))) or {pos},
            }
        )

    if not pool:
        raise HTTPException(status_code=422, detail="No usable rows found in CSV.")

    SLATE = pool
    SLATE_META = {
        "ok": True,
        "pool_size": len(pool),
        "updated_at": time.time(),
        "filename": getattr(file, "filename", "upload.csv"),
    }
    return {"ok": True, "pool_size": len(pool), "slate_id": f"dk_{time.time()}"}


@app.get("/slate")
def slate() -> Dict[str, Any]:
    return {"ok": True, "pool_size": len(SLATE), "meta": SLATE_META}


@app.get("/health")
def health() -> Dict[str, Any]:
    return {"ok": True}


@app.get("/version")
def version() -> Dict[str, Any]:
    return {"v": API_VERSION}


# -----------------------
# Builder (NFL Classic)
# -----------------------
def _group_by_pos(pool: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    g: Dict[str, List[Dict[str, Any]]] = {}
    for p in pool:
        g.setdefault(p["pos"], []).append(p)
    for k in g:
        # higher projection first, then salary (spend up bias)
        g[k].sort(key=lambda r: (r["proj"], r["salary"]), reverse=True)
    return g


def _can_place(player: Dict[str, Any], slot: str, contest_key: str) -> bool:
    return (player["pos"] in CONTESTS[contest_key]["slot_rules"].get(slot, set())) or (
        slot == "FLEX" and player["pos"] in {"RB", "WR", "TE"}
    )


def _lineup_ok(lineup: List[Dict[str, Any]], contest_key: str) -> bool:
    # No duplicate players within a lineup
    ids = [p["id"] for p in lineup]
    return len(ids) == len(set(ids))


def _spent(lineup: List[Dict[str, Any]]) -> int:
    return sum(p["salary"] for p in lineup)


def _proj(lineup: List[Dict[str, Any]]) -> float:
    return round(sum(p["proj"] for p in lineup), 2)


def _make_lineup(pool: List[Dict[str, Any]], contest_key: str, rng: random.Random) -> Optional[List[Dict[str, Any]]]:
    """
    Simple stochastic constructive search:
      - Walk slots in order, pick the best-scoring candidate that fits
      - Keep budget feasibility for remaining slots
      - Add small random jitter to avoid identical builds
    """
    meta = CONTESTS[contest_key]
    slots: List[str] = meta["slots"][:]
    cap = meta["cap"]

    # Pre-shuffle slots slightly so FLEX isn’t always last (occasionally leads to better spend)
    if rng.random() < 0.25:
        slots = slots[:-2] + [slots[-1], slots[-2]]

    lineup: List[Dict[str, Any]] = []
    used_ids: set = set()

    # Pre-sort by (proj + tiny salary bonus) to “spend up” naturally
    order = sorted(
        pool,
        key=lambda r: (r["proj"] + 0.0005 * r["salary"] + rng.random() * 0.01),
        reverse=True,
    )

    for i, slot in enumerate(slots):
        remaining = len(slots) - (i + 1)

        # min salary you must save for the rest: assume $2500 floor per slot (DST/TE floor-ish)
        min_future = remaining * 2500
        spent_so_far = _spent(lineup)
        budget_for_slot = cap - spent_so_far - min_future
        if budget_for_slot < 2500:
            return None  # infeasible

        picked = None
        for cand in order:
            if cand["id"] in used_ids:
                continue
            if not _can_place(cand, slot, contest_key):
                continue
            if cand["salary"] > budget_for_slot:
                continue
            picked = cand
            # small chance to skip a “perfect” to diversify
            if rng.random() < 0.07:
                continue
            break

        if not picked:
            return None
        lineup.append(picked)
        used_ids.add(picked["id"])

    # Final sanity
    if not _lineup_ok(lineup, contest_key):
        return None
    # Try to avoid extreme underspend: require ≥ 48.5k unless cap is impossible
    if _spent(lineup) < cap - 1500:
        # one pass: try to swap cheapest piece up
        lineup.sort(key=lambda p: p["salary"])
        for idx, p in enumerate(lineup):
            slot = meta["slots"][idx] if idx < len(meta["slots"]) else "FLEX"
            budget_now = cap - (_spent(lineup) - p["salary"])
            # find a pricier replacement that fits
            better = [
                q for q in pool
                if q["id"] not in {pl["id"] for pl in lineup}
                and _can_place(q, slot, contest_key)
                and q["salary"] <= budget_now
                and q["salary"] > p["salary"]
            ]
            if better:
                better.sort(key=lambda r: (r["proj"], r["salary"]), reverse=True)
                lineup[idx] = better[0]
                break

    return lineup


def _distinct_enough(new_ids: set, existing_lineups: List[List[Dict[str, Any]]], uniques: int) -> bool:
    if uniques <= 0:
        return True
    for L in existing_lineups:
        ids = {p["id"] for p in L}
        if len(new_ids - ids) < uniques:
            return False
    return True


@app.post("/build", response_model=BuildResponse)
def build(req: BuildRequest) -> BuildResponse:
    global LAST_CONTEST_KEY
    if not SLATE:
        raise HTTPException(status_code=422, detail="No slate loaded")

    contest_key = req.contest or "nfl_classic"
    if contest_key not in CONTESTS:
        raise HTTPException(status_code=422, detail=f"Unknown contest '{contest_key}'")
    LAST_CONTEST_KEY = contest_key

    # Filter pool to only positions that appear in this contest
    valid_pos = set()
    for s in CONTESTS[contest_key]["slots"]:
        valid_pos |= CONTESTS[contest_key]["slot_rules"][s]
    pool = [p for p in SLATE if p["pos"] in valid_pos]
    if len(pool) < len(CONTESTS[contest_key]["slots"]) * 2:
        raise HTTPException(status_code=422, detail="Slate too small for contest template")

    rng = random.Random(1337 + int(time.time()) // 5)  # rotates a bit

    lineups: List[List[Dict[str, Any]]] = []
    attempts = 0
    max_attempts = max(200, req.count * 60)

    while len(lineups) < req.count and attempts < max_attempts:
        attempts += 1
        LU = _make_lineup(pool, contest_key, rng)
        if not LU:
            continue
        ids = {p["id"] for p in LU}
        if not _distinct_enough(ids, lineups, req.uniques):
            continue
        lineups.append(LU)

    out_lineups: List[Lineup] = []
    for i, L in enumerate(lineups, start=1):
        out_lineups.append(
            Lineup(
                id=f"L{i:03d}",
                projection=_proj(L),
                salary=_spent(L),
                dup_risk=0,
                top1p_sim=0.0,
                players=[Player(**p) for p in L],
            )
        )

    return BuildResponse(
        version=API_VERSION,
        contest="NFL — Classic",
        params=req.dict(),
        pool_size=len(pool),
        notes=["built_ok" if out_lineups else "no_build"],
        lineups=out_lineups,
    )
