from fastapi import FastAPI, Response, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, ConfigDict
from typing import List, Dict, Any
from datetime import datetime, timezone
import csv, io, json, os, math, random

API_VERSION = "0.1.6"

app = FastAPI(title="BigTime DFS API", version=API_VERSION)

# Allow the Next.js dev server to call us directly if needed
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ----------------------------
# Persistence for the slate
# ----------------------------
DATA_PATH = os.path.join(os.getcwd(), "data")
os.makedirs(DATA_PATH, exist_ok=True)
SLATE_JSON = os.path.join(DATA_PATH, "slate.json")

# In-memory slate (mirrors the JSON file)
slate: Dict[str, Any] = {
    "active": False,
    "source": None,
    "pool_size": 0,
    "file": None,
    "updated_at": None,
    "slate_id": None,
    "pool": [],  # list of players (dicts)
}

def _save_slate() -> None:
    safe = dict(slate)
    # Don't dump the full pool if you don't want huge files; but we do, it’s small enough.
    with open(SLATE_JSON, "w", encoding="utf-8") as f:
        json.dump(safe, f, ensure_ascii=False, indent=2, default=str)

def _load_slate() -> None:
    if os.path.exists(SLATE_JSON):
        try:
            with open(SLATE_JSON, "r", encoding="utf-8") as f:
                saved = json.load(f)
            slate.update(saved)
        except Exception:
            # If corrupted, reset to empty
            slate.update({
                "active": False, "source": None, "pool_size": 0,
                "file": None, "updated_at": None, "slate_id": None, "pool": []
            })

@app.on_event("startup")
def startup() -> None:
    _load_slate()

# ----------------------------
# Models
# ----------------------------
class BuildRequest(BaseModel):
    correlation: float = Field(ge=0, le=1)
    sim_diversity: float = Field(ge=0, le=1)
    ownership_fade: float = Field(ge=0, le=1)

    # Extra lineup controls (accepted; simple no-op usage for now)
    uniques: int = 0
    team_limit: int = 4
    stack_min: int = 0
    stack_max: int = 0

class Lineup(BaseModel):
    model_config = ConfigDict(populate_by_name=True, ser_json_timedelta="iso8601")

    id: str
    projection: float = Field(..., description="Projected points for the lineup")
    dup_risk: float = Field(..., ge=0, le=1, alias="dupRisk", description="Estimated duplication probability [0..1]")
    top1p: float = Field(..., ge=0, le=1, description="Simulated Top 1% probability [0..1]")
    players: List[str]

class BuildResponse(BaseModel):
    version: str = Field(default=API_VERSION)
    data_source: Dict[str, Any]
    params: BuildRequest
    portfolio: List[Lineup]

REQUIRED_COLS = {"Name", "ID", "TeamAbbrev", "Salary"}

def _parse_dk_csv(file_bytes: bytes) -> List[Dict[str, Any]]:
    text = file_bytes.decode("utf-8", errors="ignore")
    reader = csv.DictReader(io.StringIO(text))
    header = set([h.strip() for h in (reader.fieldnames or [])])

    missing = REQUIRED_COLS - header
    if missing:
        raise HTTPException(
            status_code=422,
            detail=f"Missing required columns: {', '.join(sorted(missing))}"
        )

    pool: List[Dict[str, Any]] = []
    for row in reader:
        pid = (row.get("ID") or "").strip()
        name = (row.get("Name") or "").strip()

        # Handle DK header variants for position
        pos_raw = (
            row.get("Roster Position")
            or row.get("Roster Positions")
            or row.get("RosterPositions")
            or row.get("Position")
            or row.get("Positions")
            or ""
        )
        pos = [p.strip().upper() for p in pos_raw.replace("/", ",").split(",") if p.strip()]

        # Game info, optional
        game_info = (row.get("Game Info") or row.get("GameInfo") or row.get("Game") or "").strip()

        # Numeric fields
        try:
            salary = float(row.get("Salary") or "0")
        except ValueError:
            salary = 0.0

        # Optional modeling fields if present (we ignore if missing)
        try:
            proj = float(row.get("Projection") or row.get("Proj") or "0")
        except ValueError:
            proj = 0.0
        try:
            own = float(row.get("Ownership") or row.get("Own") or "0").strip("%")
        except Exception:
            own = 0.0

        pool.append({
            "id": pid,
            "name": name,
            "team": (row.get("TeamAbbrev") or "").strip().upper(),
            "positions": pos,
            "salary": salary,
            "projection": proj,
            "own": own / 100.0 if own > 1 else own,  # normalize
            "game": game_info,
        })

    return pool

# ----------------------------
# Endpoints
# ----------------------------
@app.get("/health")
def health() -> Dict[str, Any]:
    return {"ok": True}

@app.get("/version")
def version() -> Dict[str, Any]:
    return {"version": API_VERSION}

@app.get("/slate")
def get_slate() -> Dict[str, Any]:
    if not slate.get("active"):
        raise HTTPException(status_code=404, detail="No slate loaded")
    # Don’t return the giant pool here; the UI only needs the header info.
    return {
        "ok": True,
        "pool_size": slate.get("pool_size", 0),
        "slate_id": slate.get("slate_id"),
        "file": slate.get("file"),
        "updated_at": slate.get("updated_at"),
        "source": slate.get("source"),
    }

@app.post("/ingest/dk-salaries")
async def ingest_dk_salaries(file: UploadFile = File(...)) -> Dict[str, Any]:
    if not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=422, detail="Please upload a CSV file")

    data = await file.read()
    pool = _parse_dk_csv(data)

    slate.update({
        "active": True,
        "source": "uploaded_csv",
        "pool_size": len(pool),
        "file": file.filename,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "slate_id": f"dk_{datetime.now(timezone.utc).isoformat()}",
        "pool": pool,
    })
    _save_slate()
    return {"ok": True, "pool_size": len(pool), "slate_id": slate["slate_id"]}

def _mock_build(req: BuildRequest) -> List[Lineup]:
    """
    Very simple placeholder: select 8 players by 'projection' (or salary),
    then add light noise controlled by sim_diversity and correlation.
    """
    pool: List[Dict[str, Any]] = slate.get("pool", [])
    if not pool:
        return []

    # If projection is missing, derive a rough proxy from salary.
    for p in pool:
        if not p.get("projection"):
            p["projection"] = (p.get("salary", 0.0) / 1000.0) * 10.0

    # Sort by projection
    base = sorted(pool, key=lambda x: x["projection"], reverse=True)

    n_lineups = 5
    lineups: List[Lineup] = []
    rng = random.Random(1337)

    for i in range(n_lineups):
        # small diversity through shuffling window
        window = max(8, min(len(base), int(8 + req.sim_diversity * 10)))
        picks = base[:window]
        rng.shuffle(picks)
        chosen = picks[:8] if len(picks) >= 8 else picks

        # projection w/ small correlation noise
        corr = req.correlation
        proj = sum(p["projection"] for p in chosen)
        noise = (rng.random() - 0.5) * 10.0 * (1.0 - corr)
        proj = max(0.0, proj + noise)

        # dup risk/top1p placeholders
        dup = max(0.0, min(1.0, 0.15 + (0.2 * (1.0 - req.sim_diversity))))
        top1p = max(0.0, min(1.0, 0.20 * req.sim_diversity))

        # prefer player names; fall back to IDs
        players_disp = [
            (p.get("name") or p.get("id") or "").strip()
            for p in chosen
        ]

        lineups.append(
            Lineup(
                id=f"L{str(i+1).zfill(3)}",
                projection=round(proj, 2),
                dupRisk=dup,
                top1p=top1p,
                players=players_disp,
            )
        )

    return lineups

@app.post("/build")
def build(req: BuildRequest) -> BuildResponse:
    if not slate.get("active"):
        raise HTTPException(status_code=422, detail="NO_SLATE")

    portfolio = _mock_build(req)
    return BuildResponse(
        version=API_VERSION,
        data_source={
            "active": slate.get("active", False),
            "source": slate.get("source"),
            "pool_size": slate.get("pool_size", 0),
            "slate_id": slate.get("slate_id"),
            "file": slate.get("file"),
            "updated_at": slate.get("updated_at"),
        },
        params=req,
        portfolio=portfolio,
    )

@app.post("/export")
def export_csv(req: BuildRequest) -> Response:
    if not slate.get("active"):
        raise HTTPException(status_code=422, detail="NO_SLATE")

    portfolio = _mock_build(req)
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["ID", "Projection", "Dup Risk", "Top 1% (sim)", "Players"])
    for lu in portfolio:
        w.writerow([
            lu.id,
            f"{lu.projection:.2f}",
            f"{lu.dup_risk:.2%}",
            f"{lu.top1p:.2%}",
            ", ".join(lu.players),
        ])
    return Response(
        content=out.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="lineups.csv"'},
    )
