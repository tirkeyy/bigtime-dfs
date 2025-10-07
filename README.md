# BigTime DFS — Starter Pack

This is a minimal, **clickable** starter for our DFS app:
- **UI:** Next.js with three sliders and a Build button.
- **API:** FastAPI with `/health` and `/build` endpoints.
- **Docker Compose:** One command to run both.

## Prereqs
- Docker Desktop running
- Git (optional for versioning)
- (Optional) Supabase URL + anon key for future features; not required for this starter.

## Quick Start
1. Create a `.env` from the example (optional now):
   ```powershell
   copy .env.example .env
   ```

2. Build & run:
   ```powershell
   docker compose up --build
   ```

3. Open the app:
   - UI: http://localhost:3000
   - API: http://localhost:8000/docs (FastAPI swagger)

4. Test the flow:
   - The homepage has sliders for **Correlation**, **Sim Diversity**, and **Ownership Fade**.
   - Click **Build** → the UI calls its own API route, which proxies to the FastAPI service.
   - You should see a small fake portfolio returned by the backend.

## Notes
- The UI proxies browser requests through **Next.js API routes** to the backend service name `api`. This avoids CORS/searching for container IPs.
- Everything here is self-contained; no database is required for the demo.
- When we’re ready, we’ll connect Supabase and real sims in place of the stub.

## Common Issues
- **Docker not running** → open Docker Desktop until it shows *Running*.
- **Port in use** → if 3000 or 8000 are used by other apps, stop them or change ports in `docker-compose.yml`.
- **Build cache weirdness** → try `docker compose build --no-cache`.

## Commands
- Start: `docker compose up --build`
- Stop: `Ctrl+C` in the terminal, or `docker compose down`
