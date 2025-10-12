import React from "react";

type SlateInfo = {
  ok: boolean;
  pool_size?: number;
  slate_id?: string;
  file?: string;
  updated_at?: string;
};

type Lineup = {
  id: string;
  projection: number;
  dup_risk: number;
  top1p: number;
  players: string[]; // names already (from API)
};

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

const btn: React.CSSProperties = {
  padding: "10px 16px",
  borderRadius: 8,
  border: "1px solid #ccc",
  background: "#111",
  color: "#eaeaea",
  cursor: "pointer",
};

export default function Home() {
  const [apiVersion, setApiVersion] = React.useState<string>("");
  const [health, setHealth] = React.useState<string>("unknown");

  const [correlation, setCorrelation] = React.useState(0.6);
  const [simDiversity, setSimDiversity] = React.useState(0.6);
  const [ownershipFade, setOwnershipFade] = React.useState(0.2);
  const [uniques, setUniques] = React.useState(0);
  const [teamLimit, setTeamLimit] = React.useState(4);
  const [stackMin, setStackMin] = React.useState(0);
  const [stackMax, setStackMax] = React.useState(0);

  const [contest, setContest] = React.useState<"nfl_classic" | "nfl_showdown" | "nhl_classic" | "nba_classic">("nfl_classic");

  const [slate, setSlate] = React.useState<SlateInfo | null>(null);
  const [uploading, setUploading] = React.useState(false);
  const [building, setBuilding] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  const [portfolio, setPortfolio] = React.useState<Lineup[]>([]);

  // health + version + slate on load/refresh
  const refreshBasics = React.useCallback(async () => {
    try {
      const h = await fetch(`${API_URL}/health`).then(r => r.json()).catch(() => ({ ok: false }));
      setHealth(h?.ok ? "ok" : "down");
    } catch { setHealth("down"); }
    try {
      const v = await fetch(`${API_URL}/version`).then(r => r.json()).catch(() => ({}));
      setApiVersion(v?.version || "");
    } catch { setApiVersion(""); }
    try {
      const s = await fetch(`${API_URL}/slate`);
      if (s.status === 200) {
        const j = await s.json();
        setSlate({ ok: true, ...j });
      } else {
        setSlate(null);
      }
    } catch { setSlate(null); }
  }, []);

  React.useEffect(() => { refreshBasics(); }, [refreshBasics]);

  async function onUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;

    setUploading(true);
    setError(null);

    const fd = new FormData();
    fd.append("file", file);

    try {
      const r = await fetch(`${API_URL}/ingest-dk`, {
        method: "POST",
        body: fd,
      });

      if (!r.ok) {
        const txt = await r.text();
        try {
          const j = JSON.parse(txt);
          setError(`Proxy ingest failed: ${j.detail || j.message || txt}`);
        } catch {
          setError(`Proxy ingest failed: ${txt}`);
        }
        setUploading(false);
        return;
      }

      const j = await r.json();
      // Expect: { ok:true, pool_size, slate_id }
      setSlate({
        ok: true,
        pool_size: j.pool_size,
        slate_id: j.slate_id,
        file: (file as any)?.name || "upload.csv",
        updated_at: new Date().toISOString(),
      });
      setError(null);
    } catch (err: any) {
      setError(`Proxy ingest failed: ${err?.message || "fetch failed"}`);
    } finally {
      setUploading(false);
    }
  }

  async function onBuild() {
    if (!slate?.ok) {
      setError("Upload a DK players CSV to enable building.");
      return;
    }
    setBuilding(true);
    setError(null);

    try {
      const r = await fetch(`${API_URL}/build`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          // core knobs
          correlation,
          sim_diversity: simDiversity,
          ownership_fade: ownershipFade,
          // constraints
          uniques,
          team_limit: teamLimit,
          stack_min: stackMin,
          stack_max: stackMax,
          // contest template (lets API choose the correct roster rules)
          contest,
        }),
      });

      if (!r.ok) {
        const txt = await r.text();
        try {
          const j = JSON.parse(txt);
          setError(j.detail || j.message || txt);
        } catch {
          setError(txt);
        }
        setPortfolio([]);
        return;
      }

      const j = await r.json();
      // Expect something like: { version, data_source: {...}, params: {...}, portfolio: Lineup[] }
      setPortfolio(j?.portfolio || []);
    } catch (err: any) {
      setError(err?.message || "Build failed");
      setPortfolio([]);
    } finally {
      setBuilding(false);
    }
  }

  function teamLogoSrc(teamAbbrev: string, sportFolder: string) {
    // Put your images in apps/ui/public/logos/<sport>/<team>.png
    // e.g. /logos/nfl/denver-broncos-logo.png or /logos/nhl/col.png
    // If your file names are “full names”, map here; for now pass-through.
    return `/logos/${sportFolder}/${teamAbbrev}.png`;
  }

  const sportFolder = React.useMemo(() => {
    if (contest.startsWith("nfl")) return "nfl";
    if (contest.startsWith("nhl")) return "nhl";
    if (contest.startsWith("nba")) return "nba";
    return "misc";
  }, [contest]);

  return (
    <main style={{ maxWidth: 900, margin: "40px auto", padding: 16, fontFamily: "ui-sans-serif, system-ui" }}>
      <h1 style={{ fontSize: 28, fontWeight: 700, marginBottom: 8 }}>BigTime DFS — Starter</h1>
      <p style={{ color: "#666", marginBottom: 8 }}>
        API health: <b>{health}</b> • v{apiVersion || "?"}
      </p>

      <div style={{ marginBottom: 16, padding: 10, border: "1px dashed #bbb", borderRadius: 8, display: "flex", alignItems: "center", gap: 8 }}>
        <div style={{ fontWeight: 600 }}>Slate source: </div>
        <div>
          {slate?.ok ? (
            <span style={{ padding: "2px 8px", background: "#0a3", border: "1px solid #0b7e4b", borderRadius: 6 }}>
              {`Uploaded CSV - ${slate.pool_size ?? "?"} players - ${slate.file ?? "upload.csv"} - ${new Date().toLocaleTimeString()}`}
            </span>
          ) : (
            <span style={{ padding: "2px 8px", background: "#222", border: "1px solid #555", borderRadius: 6 }}>
              No slate loaded
            </span>
          )}
        </div>
        <div style={{ marginLeft: "auto" }}>
          <label style={{ display: "inline-block" }}>
            <input type="file" accept=".csv" onChange={onUpload} style={{ display: "none" }} />
            <span style={{ ...btn, background: "#0b5", borderColor: "#0b5" }}>
              {uploading ? "Uploading…" : "Upload DK CSV"}
            </span>
          </label>
        </div>
      </div>

      <div style={{ marginBottom: 10 }}>
        <label style={{ marginRight: 8, fontWeight: 600 }}>Contest:</label>
        <select
          value={contest}
          onChange={(e) => setContest(e.target.value as any)}
          style={{ padding: "6px 8px", borderRadius: 6, background: "#111", color: "#eaeaea", border: "1px solid #444" }}
        >
          <option value="nfl_classic">NFL — Classic</option>
          <option value="nfl_showdown">NFL — Showdown</option>
          <option value="nhl_classic">NHL — Classic</option>
          <option value="nba_classic">NBA — Classic</option>
        </select>
      </div>

      <div style={{ marginBottom: 8 }}>
        <label>Correlation: {correlation.toFixed(2)}</label>
        <input type="range" min={0} max={1} step={0.01}
          value={correlation}
          onChange={(e) => setCorrelation(parseFloat(e.target.value || "0"))}
          style={{ width: 800, marginLeft: 12 }} />
      </div>

      <div style={{ marginBottom: 8 }}>
        <label>Sim Diversity: {simDiversity.toFixed(2)}</label>
        <input type="range" min={0} max={1} step={0.01}
          value={simDiversity}
          onChange={(e) => setSimDiversity(parseFloat(e.target.value || "0"))}
          style={{ width: 800, marginLeft: 12 }} />
      </div>

      <div style={{ marginBottom: 8 }}>
        <label>Ownership Fade: {ownershipFade.toFixed(2)}</label>
        <input type="range" min={0} max={1} step={0.01}
          value={ownershipFade}
          onChange={(e) => setOwnershipFade(parseFloat(e.target.value || "0"))}
          style={{ width: 800, marginLeft: 12 }} />
      </div>

      <div style={{ marginBottom: 8 }}>
        <label>Uniques per lineup (required different players): {uniques}</label>
        <input type="range" min={0} max={5} step={1}
          value={uniques}
          onChange={(e) => setUniques(parseInt(e.target.value || "0", 10))}
          style={{ width: 800, marginLeft: 12 }} />
      </div>

      <div style={{ marginBottom: 8 }}>
        <label>Max players from same team: {teamLimit}</label>
        <input type="range" min={2} max={8} step={1}
          value={teamLimit}
          onChange={(e) => setTeamLimit(parseInt(e.target.value || "4", 10))}
          style={{ width: 800, marginLeft: 12 }} />
      </div>

      <div style={{ marginBottom: 8 }}>
        <label>Preferred stack (min / max): </label>
        <input
          style={{ width: 60, marginLeft: 8, marginRight: 8, padding: "4px 6px", borderRadius: 6, background: "#111", color: "#eaeaea", border: "1px solid #444" }}
          value={stackMin}
          onChange={(e) => setStackMin(parseInt(e.target.value || "0", 10))}
        />
        <input
          style={{ width: 60, padding: "4px 6px", borderRadius: 6, background: "#111", color: "#eaeaea", border: "1px solid #444" }}
          value={stackMax}
          onChange={(e) => setStackMax(parseInt(e.target.value || "0", 10))}
        />
        <div style={{ color: "#888", fontSize: 12, marginTop: 6 }}>
          Tip: start with uniques 0–2, team limit 4, stack min 0–2. If a build fails, relax settings.
        </div>
      </div>

      <div style={{ display: "flex", gap: 10, marginBottom: 10 }}>
        <button style={btn} onClick={onBuild} disabled={building}>
          {building ? "Building…" : "Build"}
        </button>
        <a href="/api/export" onClick={(e) => e.preventDefault()} /* wire later if needed */ style={btn}>Export CSV</a>
      </div>

      {error && (
        <div style={{ color: "#e44", marginBottom: 12, whiteSpace: "pre-wrap" }}>{error}</div>
      )}

      {portfolio.length > 0 && (
        <table style={{ width: "100%", borderCollapse: "collapse", marginTop: 12 }}>
          <thead>
            <tr>
              <th style={{ borderBottom: "1px solid #333" }}>ID</th>
              <th style={{ borderBottom: "1px solid #333" }}>Projection</th>
              <th style={{ borderBottom: "1px solid #333" }}>Dup Risk</th>
              <th style={{ borderBottom: "1px solid #333" }}>Top 1% (sim)</th>
              <th style={{ borderBottom: "1px solid #333" }}>Players</th>
            </tr>
          </thead>
          <tbody>
            {portfolio.map((l, i) => (
              <tr key={i}>
                <td style={{ borderBottom: "1px dashed #333" }}>{l.id}</td>
                <td style={{ borderBottom: "1px dashed #333", textAlign: "right" }}>{l.projection.toFixed(2)}</td>
                <td style={{ borderBottom: "1px dashed #333", textAlign: "right" }}>{Math.round(l.dup_risk * 100)}%</td>
                <td style={{ borderBottom: "1px dashed #333", textAlign: "right" }}>{(l.top1p * 100).toFixed(2)}%</td>
                <td style={{ borderBottom: "1px dashed #333" }}>
                  {l.players.join(", ")}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <p style={{ color: "#666", marginTop: 18 }}>API health: <b>{health}</b> • v{apiVersion || "?"}</p>
    </main>
  );
}
