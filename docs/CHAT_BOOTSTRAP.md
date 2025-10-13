# BigTime DFS — Chat Bootstrap

Repo: https://github.com/tirkeyy/bigtime-dfs
Tag: v1.0-alpha (first working end-to-end release)
Current dev branch target: v1.1-dev (to be created)

## Stack
- UI: Next.js (apps/ui), port 3000
- API: FastAPI (apps/api), port 8000
- Docker Compose: `docker compose up -d`

## How to run fresh
docker compose down --volumes --remove-orphans
if [ -d apps/ui/.next ]; then rm -rf apps/ui/.next; fi
docker compose build --no-cache
docker compose up -d
curl http://localhost:8000/version   # expect {"version":"0.1.9"}
curl http://localhost:8000/health    # expect {"ok":true}
# UI at http://localhost:3000

## Current capabilities (Alpha 1.0)
- Upload DK salaries CSV in UI (sometimes needs 2nd click; known issue).
- Build 5 lineups for NFL Classic.
- Lineup table shows per-player details (pos/team/salary/proj) in a compact line.
- Sliders update the build (Correlation, Sim Diversity, Ownership Fade, etc.)

## Known gaps / bugs
- Top 1% and Dup Risk show NaN (placeholder).
- Sometimes the CSV upload needs two attempts (UI form-data quirk).
- NFL Classic only; constraints are basic (not ILP yet).
- No injury filtering or ownership models yet.
- UI layout is dense; no logos/cards yet.

## Next milestones (v1.1)
1) True optimizer (ILP / OR-Tools) with NFL Classic constraints (QB, 2xRB, 3xWR, TE, FLEX, DST; $50k cap; team limit/uniques/stack min-max).
2) Export-to-DK CSV (one-click).
3) Logo-enhanced lineup cards w/ salary used, proj total, stack summary.
4) Injuries filter + questionable downgrade (lightweight for now).
5) Fix double-upload + ensure API version shows in UI header.
