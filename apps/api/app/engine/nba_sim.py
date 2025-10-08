from typing import List, Dict, Any, Tuple
import random

LineupDict = Dict[str, Any]
Player = Dict[str, Any]

# Active slate lives here (in-memory)
_ACTIVE: Dict[str, Any] = {
    "active": False,
    "source": None,
    "pool_size": 0,
    "slate_id": None,
    "updated_at": None,
    "file": None,          # filename (if uploaded)
    "pool": [],
}

# --- DK NBA Roster Rules ---
SALARY_CAP = 50000
# DraftKings NBA slots: PG, SG, SF, PF, C, G (PG/SG), F (SF/PF), UTIL (any)
SLOTS = ["PG", "SG", "SF", "PF", "C", "G", "F", "UTIL"]

# Mapping used to check if a player can fill a slot
def _slot_accepts(slot: str, positions: List[str]) -> bool:
    pos = set(positions)
    if slot in {"PG", "SG", "SF", "PF", "C"}:
        return slot in pos
    if slot == "G":
        return "PG" in pos or "SG" in pos
    if slot == "F":
        return "SF" in pos or "PF" in pos
    if slot == "UTIL":
        return True
    return False

def set_active_slate(*, pool: List[Player], slate_id: str, updated_at: str,
                     source: str = "uploaded_csv", file: str | None = None) -> None:
    # normalize positions into list of uppercase DK slots
    for p in pool:
        pos = p.get("positions") or []
        if isinstance(pos, str):
            pos = [x.strip().upper() for x in pos.split("/") if x.strip()]
        else:
            pos = [str(x).strip().upper() for x in pos if str(x).strip()]
        p["positions"] = pos
    _ACTIVE["active"] = True
    _ACTIVE["source"] = source
    _ACTIVE["pool_size"] = len(pool)
    _ACTIVE["slate_id"] = slate_id
    _ACTIVE["updated_at"] = updated_at
    _ACTIVE["file"] = file
    _ACTIVE["pool"] = pool

def clear_active_slate() -> None:
    for k in list(_ACTIVE.keys()):
        if k == "pool":
            _ACTIVE["pool"] = []
        elif k == "active":
            _ACTIVE["active"] = False
        else:
            _ACTIVE[k] = None if k not in {"active", "pool"} else _ACTIVE[k]

def get_active_slate_info() -> Dict[str, Any]:
    # what the UI needs for the badge
    return {k: _ACTIVE.get(k) for k in ["active","source","pool_size","slate_id","updated_at","file"]}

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
    # backstop projection if CSV had none
    if proj <= 0 and salary > 0:
        proj = max(5.0, salary / 300.0)
    # noise = "diversity"
    noise = (r.random() - 0.5) * 8.0 * (sim_diversity**1.1 if sim_diversity > 0 else 0.0)
    raw = proj + team_boost*0.18 + noise
    # chalk penalty
    penalty = ownership_fade * (own * 12.0)
    score = raw - penalty
    return score, raw

def _dup_risk(players: List[Player], ownership_fade: float) -> float:
    # ownership-based risk + chalk concentration
    owns = [float(p.get("ownership", 0.0)) for p in players]
    own_sum = sum(owns)
    chalk_cnt = sum(1 for o in owns if o >= 0.25)  # 25%+ owned as "chalk"
    risk = 0.22 + 0.85 * (own_sum / (len(players) * 0.22 if len(players)>0 else 1.0))
    risk += 0.04 * chalk_cnt
    risk -= 0.45 * ownership_fade
    return _clamp01(risk)

def _fits_any_open_slot(p: Player, open_slots: List[str]) -> bool:
    for s in open_slots:
        if _slot_accepts(s, p.get("positions", [])):
            return True
    return False

def _build_one_lineup_with_slots(r: random.Random, pool: List[Player],
                                 correlation: float, sim_diversity: float, ownership_fade: float) -> LineupDict:
    boosts = _team_scripts(r, pool, correlation)

    scored: list[tuple[float, float, Player]] = []
    for p in pool:
        s, raw = _score_player(r, p, boosts.get(p.get("team",""), 0.0), sim_diversity, ownership_fade)
        scored.append((s, raw, p))
    scored.sort(key=lambda x: x[0], reverse=True)

    # greedy fill by slots with salary cap
    open_slots = list(SLOTS)
    taken_ids: set[str] = set()
    picks: list[Player] = []
    salary = 0
    proj_sum = 0.0

    for s, raw, p in scored:
        if not open_slots:
            break
        pid = str(p.get("id") or p.get("name"))
        sal = int(p.get("salary", 0))
        if sal <= 0 or pid in taken_ids:
            continue
        # check slot + salary
        if not _fits_any_open_slot(p, open_slots):
            continue
        if salary + sal > SALARY_CAP:
            continue

        # assign to the first compatible slot (prefer specific before flex)
        target = None
        for slot in open_slots:
            if _slot_accepts(slot, p.get("positions", [])):
                target = slot
                break
        if not target:
            continue

        # take player
        open_slots.remove(target)
        taken_ids.add(pid)
        picks.append(p)
        salary += sal
        proj_sum += max(0.0, raw)

    # if we failed to fill all 8, bail (let caller try a different seed later if needed)
    if len(picks) < len(SLOTS):
        # try a soft UTIL backfill: pick best remaining any-position until 8, respecting cap
        for s, raw, p in scored:
            if len(picks) >= len(SLOTS):
                break
            pid = str(p.get("id") or p.get("name"))
            sal = int(p.get("salary", 0))
            if pid in taken_ids or sal <= 0:
                continue
            if salary + sal > SALARY_CAP:
                continue
            # UTIL-only backfill
            taken_ids.add(pid)
            picks.append(p)
            salary += sal
            proj_sum += max(0.0, raw)

    if len(picks) < len(SLOTS):
        # still invalid; return minimal shell so caller can decide
        return {
            "projection": 0.0, "dupRisk": 1.0, "top1p": 0.0,
            "players": [str(p.get("id") or p.get("name")) for p in picks],
            "invalid": True
        }

    dup = _dup_risk(picks, ownership_fade)
    top1p = _clamp01((proj_sum - 300.0)/200.0)
    return {
        "projection": round(proj_sum, 2),
        "dupRisk": round(dup, 3),
        "top1p": round(top1p, 3),
        "players": [str(p.get("id") or p.get("name")) for p in picks],
    }

def build_portfolio(*, correlation: float, sim_diversity: float, ownership_fade: float,
                    seed: int = 42, n_lineups: int = 5) -> List[LineupDict]:
    if not _ACTIVE["active"] or not _ACTIVE["pool"]:
        raise RuntimeError("NO_ACTIVE_SLATE")
    r = _rng(seed)
    pool = list(_ACTIVE["pool"])
    portfolio: List[LineupDict] = []
    tries = 0
    i = 0
    while i < n_lineups and tries < n_lineups * 8:
        lu = _build_one_lineup_with_slots(r, pool, correlation, sim_diversity, ownership_fade)
        tries += 1
        if lu.get("invalid"):
            continue
        lu["id"] = f"L{i+1:03d}"
        portfolio.append(lu)
        i += 1
    portfolio.sort(key=lambda x: x["projection"], reverse=True)
    return portfolio
