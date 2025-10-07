
from fastapi import FastAPI, Response, UploadFile, File, HTTPException
from pydantic import BaseModel, Field, ConfigDict
from typing import List, Dict, Any
from .engine.nba_sim import build_portfolio, set_active_slate, get_active_slate_info
import csv, io
from datetime import datetime, timezone

API_VERSION = "0.1.4"

app = FastAPI(title="BigTime DFS API", version=API_VERSION)
from fastapi.middleware.cors import CORSMiddleware

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class BuildRequest(BaseModel):
    correlation: float = Field(ge=0, le=1)
    sim_diversity: float = Field(ge=0, le=1)
    ownership_fade: float = Field(ge=0, le=1)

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
    header = set([h.strip() for h in reader.fieldnames or []])
    missing = REQUIRED_COLS - header
    if missing:
        raise HTTPException(status_code=422, detail=f"Missing required columns: {', '.join(sorted(missing))}")
    pool: List[Dict[str, Any]] = []
    for row in reader:
        try:
            pid = (row.get("ID") or "").strip()
            name = (row.get("Name") or "").strip()
            team = (row.get("TeamAbbrev") or "").strip()
            salary = int((row.get("Salary") or "0").strip() or "0")
            pos = (row.get("Position") or row.get("Positions") or "").strip()
            game = (row.get("GameInfo") or row.get("Game") or "").strip()
            proj = float((row.get("Projection") or row.get("Proj") or "0").strip() or "0")
            own  = float((row.get("Ownership") or row.get("Own") or "0").strip() or "0")
            if own > 1.0:
                own = own / 100.0
            pool.append({
                "id": pid or name,
                "name": name,
                "team": team,
                "salary": salary,
                "projection": proj,
                "ownership": own,
                "positions": [p.strip() for p in pos.split('/') if p.strip()] if pos else [],
                "gameinfo": game,
            })
        except Exception:
            continue
    if not pool:
        raise HTTPException(status_code=422, detail="Parsed zero players from CSV")
    return pool

def _ensure_active_slate() -> Dict[str, Any]:
    info = get_active_slate_info()
    if not info.get("active"):
        raise HTTPException(status_code=422, detail={"error":"NO_ACTIVE_SLATE","message":"Upload a DK players CSV before building."})
    return info

@app.get("/health")
def health() -> Dict[str, str]:
    return {"status": "ok"}

@app.get("/version")
def version() -> Dict[str, str]:
    return {"api": API_VERSION}

@app.get("/slate")
def slate_status() -> Dict[str, Any]:
    return get_active_slate_info()

@app.post("/ingest/dk-salaries")
async def ingest_dk_salaries(file: UploadFile = File(...)):
    data = await file.read()
    pool = _parse_dk_csv(data)
    now = datetime.now(timezone.utc).isoformat()
    slate_id = f"dk_{now}"
    set_active_slate(pool=pool, slate_id=slate_id, updated_at=now, source="uploaded_csv")
    return {"ok": True, "pool_size": len(pool), "slate_id": slate_id}

@app.post("/build", response_model=BuildResponse)
def build(req: BuildRequest) -> BuildResponse:
    info = _ensure_active_slate()
    raw = build_portfolio(
        correlation=req.correlation,
        sim_diversity=req.sim_diversity,
        ownership_fade=req.ownership_fade,
        seed=42,
        n_lineups=5,
    )
    portfolio = [Lineup(**lu) for lu in raw]
    return BuildResponse(portfolio=portfolio, params=req, data_source=info)

@app.post("/export")
def export_csv(req: BuildRequest):
    info = _ensure_active_slate()
    raw = build_portfolio(
        correlation=req.correlation,
        sim_diversity=req.sim_diversity,
        ownership_fade=req.ownership_fade,
        seed=42,
        n_lineups=5,
    )
    rows = ["LineupID,Projection,DupRisk,Top1p,Players"]
    for lu in raw:
        rows.append(f'{lu["id"]},{lu["projection"]},{lu["dupRisk"]},{lu["top1p"]},"{",".join(lu["players"])}"')
    csv_text = "\n".join(rows)
    return Response(content=csv_text, media_type="text/csv", headers={
        "Content-Disposition": 'attachment; filename="portfolio.csv"'
    })
