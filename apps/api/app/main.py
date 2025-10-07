from fastapi import FastAPI, Response
from pydantic import BaseModel, Field, ConfigDict
from typing import List, Dict, Any
from .engine.nba_sim import build_portfolio

API_VERSION = "0.1.3"

app = FastAPI(title="BigTime DFS API", version=API_VERSION)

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
    params: BuildRequest
    portfolio: List[Lineup]

@app.get("/health")
def health() -> Dict[str, str]:
    return {"status": "ok"}

@app.get("/version")
def version() -> Dict[str, str]:
    return {"api": API_VERSION}

@app.post("/build", response_model=BuildResponse)
def build(req: BuildRequest) -> BuildResponse:
    raw = build_portfolio(
        correlation=req.correlation,
        sim_diversity=req.sim_diversity,
        ownership_fade=req.ownership_fade,
        seed=42,
        n_lineups=5,
    )
    portfolio = [Lineup(**lu) for lu in raw]
    return BuildResponse(portfolio=portfolio, params=req)

@app.post("/export")
def export_csv(req: BuildRequest):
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
