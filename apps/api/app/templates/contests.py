# apps/api/app/templates/contests.py
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Literal, Optional, Set, Tuple

# ---------------------------
# Data models
# ---------------------------

SlotName = str
DKPos = Literal[
    "QB", "RB", "WR", "TE", "DST",          # NFL
    "PG", "SG", "SF", "PF", "C", "G", "F",  # NBA
    "C", "W", "D", "G", "UTIL"              # NHL (note: "G" here is Goalie)
]

@dataclass(frozen=True)
class ContestSlot:
    """A single roster slot with a set of allowed DK positions."""
    name: SlotName
    allowed: Set[str]

    def accepts(self, player_pos: str) -> bool:
        return player_pos.upper() in self.allowed


@dataclass(frozen=True)
class ContestTemplate:
    """Contest constraints for a slate."""
    key: str                     # stable key, e.g. "nfl_classic"
    sport: str                   # "nfl" | "nba" | "nhl" | ...
    name: str                    # Human label
    salary_cap: int              # e.g., 50000
    max_from_team: Optional[int] # optional per-contest team limit (None = use UI value)
    slots: Tuple[ContestSlot, ...]  # ordered slots for a lineup

    # Pre-computed fast checks
    all_allowed_positions: Set[str] = field(init=False)

    def __post_init__(self):
        object.__setattr__(
            self, "all_allowed_positions",
            set().union(*[s.allowed for s in self.slots])
        )

    @property
    def size(self) -> int:
        return len(self.slots)


# ---------------------------
# Contest library
# ---------------------------

NFL_CLASSIC = ContestTemplate(
    key="nfl_classic",
    sport="nfl",
    name="NFL — Classic",
    salary_cap=50000,
    max_from_team=None,   # UI controls this; set an int to hard-lock
    slots=(
        ContestSlot("QB",   {"QB"}),
        ContestSlot("RB1",  {"RB"}),
        ContestSlot("RB2",  {"RB"}),
        ContestSlot("WR1",  {"WR"}),
        ContestSlot("WR2",  {"WR"}),
        ContestSlot("WR3",  {"WR"}),
        ContestSlot("TE",   {"TE"}),
        ContestSlot("FLEX", {"RB", "WR", "TE"}),
        ContestSlot("DST",  {"DST"}),  # DK uses DST for defense/special teams
    ),
)

NFL_SHOWDOWN = ContestTemplate(
    key="nfl_showdown",
    sport="nfl",
    name="NFL — Showdown (CPT + 5 UTIL)",
    salary_cap=50000,
    max_from_team=None,
    # NOTE: Salary multiplier logic for CPT is handled in the builder (1.5x salary)
    slots=(
        ContestSlot("CPT",  {"QB", "RB", "WR", "TE", "DST"}),
        ContestSlot("UTIL1", {"QB", "RB", "WR", "TE", "DST"}),
        ContestSlot("UTIL2", {"QB", "RB", "WR", "TE", "DST"}),
        ContestSlot("UTIL3", {"QB", "RB", "WR", "TE", "DST"}),
        ContestSlot("UTIL4", {"QB", "RB", "WR", "TE", "DST"}),
        ContestSlot("UTIL5", {"QB", "RB", "WR", "TE", "DST"}),
    ),
)

NBA_CLASSIC = ContestTemplate(
    key="nba_classic",
    sport="nba",
    name="NBA — Classic",
    salary_cap=50000,
    max_from_team=None,
    slots=(
        ContestSlot("PG", {"PG"}),
        ContestSlot("SG", {"SG"}),
        ContestSlot("SF", {"SF"}),
        ContestSlot("PF", {"PF"}),
        ContestSlot("C",  {"C"}),
        ContestSlot("G",  {"PG", "SG"}),
        ContestSlot("F",  {"SF", "PF"}),
        ContestSlot("UTIL", {"PG", "SG", "SF", "PF", "C"}),
    ),
)

NHL_CLASSIC = ContestTemplate(
    key="nhl_classic",
    sport="nhl",
    name="NHL — Classic",
    salary_cap=50000,
    max_from_team=None,
    # DK NHL is typically: C, W, W, D, D, G, UTIL, UTIL
    slots=(
        ContestSlot("C", {"C"}),
        ContestSlot("W1", {"W"}),
        ContestSlot("W2", {"W"}),
        ContestSlot("D1", {"D"}),
        ContestSlot("D2", {"D"}),
        ContestSlot("G", {"G"}),
        ContestSlot("UTIL1", {"C", "W", "D"}),
        ContestSlot("UTIL2", {"C", "W", "D"}),
    ),
)

TEMPLATES: Dict[str, ContestTemplate] = {
    t.key: t
    for t in (NFL_CLASSIC, NFL_SHOWDOWN, NBA_CLASSIC, NHL_CLASSIC)
}


def get_template(key: str) -> ContestTemplate:
    """Resolve a template by a human-ish key (case-insensitive, tolerant of spaces/underscores)."""
    k = key.strip().lower().replace(" ", "_")
    if k in TEMPLATES:
        return TEMPLATES[k]
    # small convenience: allow things like "NFL - Classic" or "nfl classic"
    if "nfl" in k and "showdown" in k:
        return NFL_SHOWDOWN
    if "nfl" in k:
        return NFL_CLASSIC
    if "nba" in k:
        return NBA_CLASSIC
    if "nhl" in k:
        return NHL_CLASSIC
    # default safe fallback
    return NFL_CLASSIC


# ---------------------------
# Pool & lineup helpers
# ---------------------------

def normalize_pos(pos_raw: str) -> str:
    """Normalize DK CSV position strings like 'RB', 'RB/WR', 'UTIL' → primary tokens."""
    # For pool indexing we keep the primary DK tag (first token)
    # For FLEX checks we use the full set where needed.
    return (pos_raw or "").strip().upper().split("/")[0]


def eligible_positions_set(pos_raw: str) -> Set[str]:
    """Return the full set of DK positions a player claims (handles 'RB/WR' etc.)."""
    return {p.strip().upper() for p in (pos_raw or "").split("/") if p.strip()}


def filter_pool_for_template(
    pool: List[Dict],
    template: ContestTemplate,
) -> List[Dict]:
    """
    Keep only players whose position appears in at least one slot's allowed set.
    Expect each 'player' dict to have keys: 'id', 'name', 'pos', 'team', 'salary', etc.
    """
    allowed = template.all_allowed_positions
    out: List[Dict] = []
    for p in pool:
        pos = normalize_pos(p.get("pos") or p.get("Position") or p.get("Roster Position") or "")
        # Some CSVs put DST as 'DST' or 'D/ST'; normalize D/ST to DST.
        if pos in {"D/ST", "DST"}:
            pos = "DST"
        if pos in allowed or (eligible_positions_set(p.get("pos", "")) & allowed):
            q = dict(p)
            q["pos"] = pos
            out.append(q)
    return out


def validate_lineup(
    lineup: List[Dict],
    template: ContestTemplate,
    salary_cap: Optional[int] = None,
    max_from_team: Optional[int] = None,
) -> Tuple[bool, List[str], int]:
    """
    Validate a lineup against a contest template.

    lineup: list of player dicts, each with at least:
      - 'id' (or 'pid')
      - 'pos' (normalized)
      - 'team'
      - 'salary' (int)

    Returns: (ok, errors, total_salary)
    """
    errors: List[str] = []

    if len(lineup) != template.size:
        errors.append(f"Wrong roster size: got {len(lineup)}, need {template.size}")
        return False, errors, sum(int(p.get("salary", 0)) for p in lineup)

    total_salary = 0
    used_ids: Set[str] = set()
    team_counts: Dict[str, int] = {}

    # Copy so we can consume positions as we match to slots.
    remaining_players = [dict(p) for p in lineup]

    # Greedy assignment: try to place each slot with a matching player.
    assigned: List[Tuple[ContestSlot, Dict]] = []

    for slot in template.slots:
        matched_idx = -1
        for idx, p in enumerate(remaining_players):
            pid = str(p.get("id") or p.get("pid") or p.get("ID") or "")
            pos = str(p.get("pos") or "").upper()
            # In case builder sent 'RB/WR' style, expand:
            pos_set = eligible_positions_set(pos) if "/" in (p.get("pos") or "") else {pos}
            if slot.allowed & pos_set and pid not in used_ids:
                matched_idx = idx
                assigned.append((slot, p))
                used_ids.add(pid)
                break

        if matched_idx < 0:
            errors.append(f"Missing slot '{slot.name}' (allowed: {sorted(slot.allowed)})")
        else:
            remaining_players.pop(matched_idx)

    # Salary & team checks
    for _, p in assigned:
        try:
            total_salary += int(p.get("salary") or p.get("Salary") or 0)
        except Exception:
            errors.append(f"Invalid salary for player: {p.get('name') or p.get('Name')}")
        team = str(p.get("team") or p.get("Team") or "").upper()
        if team:
            team_counts[team] = team_counts.get(team, 0) + 1

    cap = int(salary_cap or template.salary_cap)
    if total_salary > cap:
        errors.append(f"Over salary cap: {total_salary} > {cap}")

    limit = max_from_team if max_from_team is not None else template.max_from_team
    if isinstance(limit, int):
        for t, n in team_counts.items():
            if n > limit:
                errors.append(f"Team limit exceeded: {t} has {n} (limit {limit})")

    ok = len(errors) == 0
    return ok, errors, total_salary
