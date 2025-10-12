from __future__ import annotations

from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel, Field, ConfigDict
from typing import Any, Dict, List, Optional
from datetime import datetime, timezone
import csv
import io
import json
import random as rnd
import os


# --------------------------------------------------------------------------------------
# App / version
# --------------------------------------------------------------------------------------
API_VERSION = "0.1.8"  # bump after dup-fix

app = FastAPI(title="BigTime DFS API", version=API_VERSION)

# Local dev UI origin
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "..", "data")
DATA_DIR = os.path.abspath(DATA_DIR)
os.makedirs(DATA_DIR, exist_ok=True)
SLATE_JSON = os.path.join(DATA_DIR, "slate.json")

# In-memory pool
POOL: List[Dict[str, Any]] = []  # each: {id,name,team,proj,own,game,pos}
SLATE_META: Dict[str, Any] = {
    "active": False,
    "source": "none",
    "pool_size": 0,
    "slate_id": None,
    "updated_at": None,
    "file": None,
}


# --------------------------------------------------------------------------------------
# Models
# --------------------------------------------------------------------------------------
class BuildRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True, ser_json_timedelta="iso8601")
    correlation: float = Field(ge=0.0, le=1.0, description="Correlation factor [0..1]")
    sim_diversity: float = Field(ge=0.0, le=1.0, description="Simulation diversity [0..1]")
    ownership_fade: float = Field(ge=0.0, le=1.0, description="Ownership fade [0..1]")
    uniques: int = Field(ge=0, default=0, description="Required different players per lineup")
    max_team: int = Field(ge=1, default=4, description="Max players from same team")
    stack_min: int = Field(ge=0, default=0, description="Preferred minimum stack size (soft)")
    stack_max: int = Field(ge=0, default=0, description="Preferred maximum stack size (soft)")


class Lineup(BaseModel):
    id: str
    projection: float
    dup_risk: float = 0.0
    top1p: float = 0.0
    players: List[str]


class BuildResponse(BaseModel):
    version: str = Field(default=API_VERSION)
    data_source: Dict[str, Any]
    params: BuildRequest
    portfolio: List[Lineup]


# --------------------------------------------------------------------------------------
# Helpers: slate persistence
# --------------------------------------------------------------------------------------
def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _save_slate_meta() -> None:
    meta = dict(SLATE_META)
    meta["pool_size"] = len(POOL)
    with open(SLATE_JSON, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)


def _load_slate_meta() -> None:
    global SLATE_META
    if os.path.exists(SLATE_JSON):
        try:
            with open(SLATE_JSON, "r", encoding="utf-8") as f:
                meta = json.load(f)
            # keep only known keys
            SLATE_META.update({
                "active": bool(meta.get("active")),
                "source": meta.get("source") or "none",
                "pool_size": int(meta.get("pool_size") or 0),
                "slate_id": meta.get("slate_id"),
                "updated_at": meta.get("updated_at"),
                "file": meta.get("file"),
            })
        except Exception:
            # ignore bad file
            pass


# Load persisted meta at boot (note: POOL is in-memory only for now)
_load_slate_meta()


# --------------------------------------------------------------------------------------
# Helpers: DK CSV parsing (robust to minor header variants)
# --------------------------------------------------------------------------------------
REQUIRED_COLS = {"Name", "ID", "TeamAbbrev", "Salary"}


def _get(row: Dict[str, str], *keys: str) -> str:
    for k in keys:
        if k in row and row[k] is not None:
            v = str(row[k]).strip()
            if v != "":
                return v
    return ""


def parse_dk_csv(file_bytes: bytes) -> List[Dict[str, Any]]:
    """
    Parses a DK export CSV into a normalized pool list:
    {id, name, team, proj, own, game, pos}
    Tries to be resilient to header variations (Roster Position/Positions, AvgPointsPerGame, etc).
    """
    text = file_bytes.decode("utf-8", errors="ignore")
    reader = csv.DictReader(io.StringIO(text))
    header = set(h.strip() for h in (reader.fieldnames or []))

    missing = REQUIRED_COLS - header
    if missing:
        # Accept "Roster Position" as a replacement for "Position"
        # but ID/Name/TeamAbbrev/Salary must exist
        raise HTTPException(
            status_code=422,
            detail=f"Missing required columns: {', '.join(sorted(missing))}",
        )

    pool: List[Dict[str, Any]] = []

    for row in reader:
        pid = _get(row, "ID")
        name = _get(row, "Name")
        team = _get(row, "TeamAbbrev")
        salary_s = _get(row, "Salary")
        pos_raw = _get(row, "Roster Position", "Roster Positions", "Position", "Positions")
        game = _get(row, "Game Info", "Game", "GameInfo")

        # projection: prefer AvgPointsPerGame if present; fallback to simple salary scaling
        proj_s = _get(row, "AvgPointsPerGame", "FPPG", "Projection", "Proj")
        try:
            proj = float(proj_s)
        except Exception:
            try:
                proj = float(salary_s) / 100.0  # crude fallback
            except Exception:
                proj = 0.0

        own_s = _get(row, "Ownership", "Own", "Proj Own", "Projected Ownership")
        try:
            own = float(own_s)
            # if looks like a percent, normalize
            if own > 1.5:
                own = own / 100.0
        except Exception:
            own = 0.0

        pos = [p.strip().upper() for p in pos_raw.replace("/", ",").split(",") if p.strip()] if pos_raw else []

        pool.append(
            {
                "id": pid,
                "name": name,
                "team": team,
                "proj": float(proj),
                "own": float(own),
                "game": game,
                "pos": pos,
            }
        )

    return pool


# --------------------------------------------------------------------------------------
# Builder utilities (with no-dup fix)
# --------------------------------------------------------------------------------------
def _canon_name(name: str) -> str:
    n = (name or "").strip().lower()
    # remove common showdown marker
    n = n.replace(" (cpt)", "").replace("(cpt)", "")
    # squeeze spaces + remove periods
    n = n.replace(".", " ")
    return " ".join(n.split())


def _player_key(p: Dict[str, Any]) -> str:
    pid = str(p.get("id") or "").strip()
    if pid:
        return f"id:{pid}"
    return f"name:{_canon_name(p.get('name') or '')}"


def base_weight(p: Dict[str, Any], params: BuildRequest) -> float:
    # simple: projection up, ownership fade down
    w = max(p["proj"], 0.0) + 1.0
    if params.ownership_fade > 0 and p.get("own", 0.0) > 0:
        w *= (1.0 - params.ownership_fade * p["own"])  # fade popular
        if w < 0:
            w = 0.0
    return w


def pick_lineup(pool: List[Dict[str, Any]], params: BuildRequest) -> Optional[List[Dict[str, Any]]]:
    ROSTER_SIZE = 5  # keep simple; adjust later per sport

    lineup: List[Dict[str, Any]] = []
    team_counts: Dict[str, int] = {}
    seen_keys: set[str] = set()

    # start with a weighted pick
    weights = [base_weight(p, params) for p in pool]
    if sum(weights) <= 0:
        return None
    first = rnd.choices(pool, weights=weights, k=1)[0]
    lineup.append(first)
    team_counts[first["team"]] = 1
    seen_keys.add(_player_key(first))

    while len(lineup) < ROSTER_SIZE:
        dyn_w: List[float] = []
        for p in pool:
            key = _player_key(p)

            # No duplicate players in same lineup
            if key in seen_keys:
                dyn_w.append(0.0)
                continue

            # Team constraint
            if team_counts.get(p["team"], 0) >= params.max_team:
                dyn_w.append(0.0)
                continue

            w = base_weight(p, params)

            # soft correlation bonus for same team
            if params.correlation > 0 and team_counts:
                bonus = 1.0 + params.correlation * (team_counts.get(p["team"], 0) * 0.3)
                w *= bonus

            dyn_w.append(max(w, 0.0))

        if sum(dyn_w) <= 0:
            return None

        nxt = rnd.choices(pool, weights=dyn_w, k=1)[0]
        lineup.append(nxt)
        team_counts[nxt["team"]] = team_counts.get(nxt["team"], 0) + 1
        seen_keys.add(_player_key(nxt))

    # soft stack bounds
    if params.stack_min or params.stack_max:
        largest_stack = max(team_counts.values() or [1])
        if params.stack_min and largest_stack < params.stack_min:
            pass  # soft: allow
        if params.stack_max and largest_stack > params.stack_max:
            return None

    return lineup


def score_lineup(players: List[Dict[str, Any]]) -> float:
    # naïve sum of projections
    return float(sum(max(p["proj"], 0.0) for p in players))


# --------------------------------------------------------------------------------------
# Endpoints
# --------------------------------------------------------------------------------------
@app.get("/health")
def health() -> Dict[str, Any]:
    return {"ok": True}


@app.get("/version")
def version() -> Dict[str, Any]:
    return {"version": API_VERSION}


@app.get("/slate")
def get_slate() -> Dict[str, Any]:
    meta = dict(SLATE_META)
    meta["pool_size"] = len(POOL)
    return meta


@app.post("/ingest-dk")
async def ingest_dk(file: UploadFile = File(...)) -> Dict[str, Any]:
    """
    Upload DK salaries CSV -> normalize -> set as active pool.
    Persists minimal slate metadata to data/slate.json (for UI display).
    """
    try:
        content = await file.read()
        pool = parse_dk_csv(content)
        if not pool:
            raise HTTPException(status_code=422, detail="Parsed pool is empty")

        # Swap in
        global POOL, SLATE_META
        POOL = pool
        SLATE_META.update(
            {
                "active": True,
                "source": "uploaded_csv",
                "pool_size": len(POOL),
                "slate_id": f"dk_{_now_iso()}",
                "updated_at": _now_iso(),
                "file": file.filename or "upload.csv",
            }
        )
        _save_slate_meta()

        return {"ok": True, "pool_size": len(POOL), "slate_id": SLATE_META["slate_id"]}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Ingest failed: {e}") from e


@app.post("/build", response_model=BuildResponse)
def build(params: BuildRequest) -> BuildResponse:
    if not SLATE_META.get("active") or not POOL:
        raise HTTPException(status_code=400, detail="No slate loaded")

    # seed randomness so different sliders -> different samples
    seed_val = int((params.correlation * 1000) + (params.sim_diversity * 10000) + (params.ownership_fade * 100000))
    seed_val ^= int(datetime.utcnow().timestamp())  # add time entropy so button clicks vary
    rnd.seed(seed_val)

    portfolio: List[Lineup] = []
    built_keys: List[List[str]] = []  # for "uniques per lineup" across already-built lineups

    TARGET = 5
    attempts = 0
    while len(portfolio) < TARGET and attempts < 400:
        attempts += 1
        lu = pick_lineup(POOL, params)
        if not lu:
            continue

        # enforce "uniques per lineup" across built lineups using canonical keys
        if params.uniques > 0 and built_keys:
            new_keys = {_player_key(p) for p in lu}
            conflict = False
            for bk in built_keys:
                same = len(new_keys & set(bk))
                if (5 - same) < params.uniques:
                    conflict = True
                    break
            if conflict:
                continue

        proj = score_lineup(lu)
        names = [p["name"] for p in lu]

        # very rough dup risk / top1%
        dup_risk = 0.13  # placeholder
        top1p = max(0.0, min(0.1, proj / 2000.0))

        lineup_id = f"L{len(portfolio)+1:03d}"
        portfolio.append(
            Lineup(
                id=lineup_id,
                projection=round(proj, 2),
                dup_risk=dup_risk,
                top1p=top1p,
                players=names,
            )
        )
        built_keys.append([_player_key(p) for p in lu])

    if len(portfolio) == 0:
        raise HTTPException(
            status_code=422,
            detail=f"UNABLE_TO_BUILD: built=0 requested={TARGET} attempts={attempts}",
        )

    return BuildResponse(
        data_source={
            "active": SLATE_META.get("active", False),
            "source": SLATE_META.get("source"),
            "pool_size": len(POOL),
            "slate_id": SLATE_META.get("slate_id"),
            "updated_at": SLATE_META.get("updated_at"),
            "file": SLATE_META.get("file"),
        },
        params=params,
        portfolio=portfolio,
    )
