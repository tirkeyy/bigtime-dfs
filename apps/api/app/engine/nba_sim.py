
from typing import List, Dict, Any, Tuple
import random

LineupDict = Dict[str, Any]
Player = Dict[str, Any]

_ACTIVE: Dict[str, Any] = {
    "active": False,
    "source": None,
    "pool_size": 0,
    "slate_id": None,
    "updated_at": None,
    "pool": [],
}

SALARY_CAP = 50000
LINEUP_SIZE = 8

def set_active_slate(*, pool: List[Player], slate_id: str, updated_at: str, source: str = "uploaded_csv") -> None:
    _ACTIVE["active"] = True
    _ACTIVE["source"] = source
    _ACTIVE["pool_size"] = len(pool)
    _ACTIVE["slate_id"] = slate_id
    _ACTIVE["updated_at"] = updated_at
    _ACTIVE["pool"] = pool

def get_active_slate_info() -> Dict[str, Any]:
    return {k: _ACTIVE[k] for k in ["active","source","pool_size","slate_id","updated_at"]}

def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, float(x)))

def _rng(seed: int) -> random.Random:
    return random.Random(seed)

def _team_scripts(r: random.Random, players: List[Player], correlation: float) -> Dict[str, float]:
    teams = sorted({p.get("team","") for p in players})
    boosts = {}
    for t in teams:
        base = (r.random() - 0.5) * 12.0 * (0.4 + 0.6*correlation)
        boosts[t] = base
    return boosts

def _score_player(r: random.Random, p: Player, team_boost: float, sim_diversity: float, ownership_fade: float):
    proj = float(p.get("projection", 0.0))
    own = float(p.get("ownership", 0.0))
    salary = int(p.get("salary", 0))
    if proj <= 0 and salary > 0:
        proj = max(5.0, salary / 300.0)
    noise = (r.random() - 0.5) * 8.0 * (sim_diversity**1.1 if sim_diversity > 0 else 0.0)
    raw = proj + team_boost*0.18 + noise
    penalty = ownership_fade * (own * 12.0)
    score = raw - penalty
    return score, raw

def _dup_risk(players: List[Player], ownership_fade: float) -> float:
    own_sum = sum(float(p.get("ownership", 0.0)) for p in players)
    risk = 0.25 + 0.8 * (own_sum / (len(players) * 0.22 if len(players)>0 else 1.0))
    risk -= 0.45 * ownership_fade
    return _clamp01(risk)

def _build_one_lineup(r: random.Random, pool: List[Player], correlation: float, sim_diversity: float, ownership_fade: float) -> LineupDict:
    boosts = _team_scripts(r, pool, correlation)
    scored = []
    for p in pool:
        s, raw = _score_player(r, p, boosts.get(p.get("team",""), 0.0), sim_diversity, ownership_fade)
        scored.append((s, raw, p))
    scored.sort(key=lambda x: x[0], reverse=True)

    salary, picks, proj_sum = 0, [], 0.0
    for s, raw, p in scored:
        if len(picks) >= LINEUP_SIZE:
            break
        sal = int(p.get("salary", 0))
        if sal <= 0:
            continue
        if salary + sal > SALARY_CAP:
            continue
        picks.append(p)
        salary += sal
        proj_sum += max(0.0, raw)

    dup = _dup_risk(picks, ownership_fade)
    top1p = _clamp01((proj_sum - 300.0)/200.0)
    return {
        "projection": round(proj_sum, 2),
        "dupRisk": round(dup, 3),
        "top1p": round(top1p, 3),
        "players": [str(p.get("id") or p.get("name")) for p in picks],
    }

def build_portfolio(*, correlation: float, sim_diversity: float, ownership_fade: float, seed: int = 42, n_lineups: int = 5) -> List[LineupDict]:
    if not _ACTIVE["active"] or not _ACTIVE["pool"]:
        raise RuntimeError("NO_ACTIVE_SLATE")
    r = _rng(seed)
    pool = list(_ACTIVE["pool"])
    portfolio: List[LineupDict] = []
    for i in range(n_lineups):
        lu = _build_one_lineup(r, pool, correlation, sim_diversity, ownership_fade)
        lu["id"] = f"L{i+1:03d}"
        portfolio.append(lu)
    portfolio.sort(key=lambda x: x["projection"], reverse=True)
    return portfolio
