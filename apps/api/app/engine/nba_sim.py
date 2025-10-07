from typing import List, Dict, Any, Tuple
import os, json, random

LineupDict = Dict[str, Any]
Player = Dict[str, Any]

ROOT = os.path.dirname(os.path.dirname(__file__))
DATA_FILE = os.path.join(ROOT, "..", "data", "players.json")
SALARY_CAP = 50000
LINEUP_SIZE = 8

def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, float(x)))

def _rng(seed: int) -> random.Random:
    return random.Random(seed)

def _fallback_players() -> List[Player]:
    # Minimal emergency pool so the API never 500s if data isn't present
    return [
        {"id":"F01","name":"Fallback A","team":"AAA","salary":9000,"projection":45.0,"ownership":0.25},
        {"id":"F02","name":"Fallback B","team":"AAA","salary":8500,"projection":42.0,"ownership":0.20},
        {"id":"F03","name":"Fallback C","team":"BBB","salary":8000,"projection":39.0,"ownership":0.18},
        {"id":"F04","name":"Fallback D","team":"BBB","salary":7500,"projection":36.0,"ownership":0.16},
        {"id":"F05","name":"Fallback E","team":"CCC","salary":7000,"projection":34.0,"ownership":0.15},
        {"id":"F06","name":"Fallback F","team":"CCC","salary":6800,"projection":33.0,"ownership":0.14},
        {"id":"F07","name":"Fallback G","team":"DDD","salary":6500,"projection":31.0,"ownership":0.13},
        {"id":"F08","name":"Fallback H","team":"DDD","salary":6200,"projection":29.0,"ownership":0.12},
        {"id":"F09","name":"Fallback I","team":"EEE","salary":6000,"projection":28.0,"ownership":0.10},
        {"id":"F10","name":"Fallback J","team":"EEE","salary":5800,"projection":27.0,"ownership":0.10},
    ]

def _load_players() -> List[Player]:
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return _fallback_players()

def _team_scripts(r: random.Random, players: List[Player], correlation: float) -> Dict[str, float]:
    teams = sorted({p["team"] for p in players})
    boosts = {}
    for t in teams:
        base = (r.random() - 0.5) * 12.0 * (0.4 + 0.6*correlation)
        boosts[t] = base
    return boosts

def _score_player(r: random.Random, p: Player, team_boost: float, sim_diversity: float, ownership_fade: float):
    noise = (r.random() - 0.5) * 8.0 * (sim_diversity**1.1 if sim_diversity > 0 else 0.0)
    raw = p["projection"] + team_boost*0.18 + noise
    penalty = ownership_fade * (p["ownership"] * 12.0)
    score = raw - penalty
    return score, raw

def _dup_risk(players: List[Player], ownership_fade: float) -> float:
    own_sum = sum(p["ownership"] for p in players)
    risk = 0.25 + 0.8 * (own_sum / (len(players) * 0.22))
    risk -= 0.45 * ownership_fade
    return _clamp01(risk)

def _build_one_lineup(r: random.Random, pool: List[Player], correlation: float, sim_diversity: float, ownership_fade: float) -> LineupDict:
    boosts = _team_scripts(r, pool, correlation)
    scored = []
    for p in pool:
        s, raw = _score_player(r, p, boosts[p["team"]], sim_diversity, ownership_fade)
        scored.append((s, raw, p))
    scored.sort(key=lambda x: x[0], reverse=True)

    salary, picks, proj_sum = 0, [], 0.0
    for s, raw, p in scored:
        if len(picks) >= LINEUP_SIZE:
            break
        if salary + p["salary"] > SALARY_CAP:
            continue
        picks.append(p)
        salary += p["salary"]
        proj_sum += max(0.0, raw)

    dup = _dup_risk(picks, ownership_fade)
    top1p = _clamp01((proj_sum - 300.0)/200.0)
    return {
        "projection": round(proj_sum, 2),
        "dupRisk": round(dup, 3),
        "top1p": round(top1p, 3),
        "players": [p["id"] for p in picks],
    }

def build_portfolio(*, correlation: float, sim_diversity: float, ownership_fade: float, seed: int = 42, n_lineups: int = 5) -> List[LineupDict]:
    r = _rng(seed)
    players = _load_players()
    portfolio: List[LineupDict] = []
    for i in range(n_lineups):
        lu = _build_one_lineup(r, players, correlation, sim_diversity, ownership_fade)
        lu["id"] = f"L{i+1:03d}"
        portfolio.append(lu)
    portfolio.sort(key=lambda x: x["projection"], reverse=True)
    return portfolio
