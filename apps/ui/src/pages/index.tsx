import * as React from "react";

const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE?.replace(/\/+$/, "") || "http://localhost:8000";

type SlateInfo =
  | {
      active: true;
      source: "uploaded_csv";
      pool_size: number;
      slate_id: string;
      updated_at: string;
      file: string;
    }
  | { active: false };

type BuildRow = {
  id: string;
  projection: number;
  dup_risk: number;
  top1p: number;
  players: string[]; // names coming from API
};

export default function Home() {
  // sliders / params
  const [correlation, setCorrelation] = React.useState(0.6);
  const [simDiversity, setSimDiversity] = React.useState(0.6);
  const [ownershipFade, setOwnershipFade] = React.useState(0.2);
  const [uniques, setUniques] = React.useState(0);
  const [maxTeam, setMaxTeam] = React.useState(4);
  const [stackMin, setStackMin] = React.useState(0);
  const [stackMax, setStackMax] = React.useState(0);

  // ui state
  const [apiVersion, setApiVersion] = React.useState<string>("");
  const [health, setHealth] = React.useState<string>("unknown");
  const [slate, setSlate] = React.useState<SlateInfo>({ active: false });
  const [building, setBuilding] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const fileInputRef = React.useRef<HTMLInputElement>(null);
  const [portfolio, setPortfolio] = React.useState<BuildRow[]>([]);

  // ---- helpers -------------------------------------------------------------

  async function refreshMeta() {
    try {
      const h = await fetch(`${API_BASE}/health`).then((r) => r.json());
      setHealth(h && h.ok ? "ok" : "down");
    } catch {
      setHealth("down");
    }
    try {
      const v = await fetch(`${API_BASE}/version`).then((r) => r.json());
      setApiVersion(v?.version || "");
    } catch {
      setApiVersion("");
    }
  }

  async function refreshSlate() {
    try {
      const s = await fetch(`${API_BASE}/slate`).then((r) =>
        r.status === 404 ? { active: false } : r.json()
      );
      setSlate(s as SlateInfo);
    } catch {
      setSlate({ active: false });
    }
  }

  // ---- effects -------------------------------------------------------------

  React.useEffect(() => {
    refreshMeta();
    refreshSlate();
  }, []);

  // ---- actions -------------------------------------------------------------

  async function onUploadChange(e: React.ChangeEvent<HTMLInputElement>) {
    setError(null);
    const file = e.target.files?.[0];
    if (!file) return;

    const fd = new FormData();
    fd.append("file", file, file.name);

    try {
      const r = await fetch(`${API_BASE}/ingest-dk`, {
        method: "POST",
        body: fd,
      });
      if (!r.ok) {
        const msg = await r.text();
        setError(`Proxy ingest failed: ${msg || r.status}`);
        return;
      }
      // success => re-read slate from API so banner updates
      await refreshSlate();
    } catch (err: any) {
      setError(`Proxy ingest failed: ${err?.message || "fetch failed"}`);
    } finally {
      // reset the file input so user can re-upload the same file if desired
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  }

  async function onBuild(e: React.MouseEvent) {
    e.preventDefault();
    setError(null);
    setPortfolio([]);

    // lightweight guard
    if (!("active" in slate) || slate.active !== true) {
      setError("Upload a DK players CSV to enable building.");
      return;
    }

    setBuilding(true);
    try {
      const r = await fetch(`${API_BASE}/build`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          correlation,
          sim_diversity: simDiversity,
          ownership_fade: ownershipFade,
          uniques,
          max_team: maxTeam,
          stack_min: stackMin,
          stack_max: stackMax,
        }),
      });

      if (!r.ok) {
        const msg = await r.text();
        setError(msg || `Build failed (${r.status})`);
        return;
      }

      const data = await r.json();
      // Expect: { version, data_source, params, portfolio }
      const rows: BuildRow[] = (data?.portfolio || []).map((x: any, i: number) => ({
        id: `L${String(i + 1).padStart(3, "0")}`,
        projection: x.projection ?? 0,
        dup_risk: x.dupRisk ?? 0,
        top1p: x.top1p ?? 0,
        players: x.players ?? [],
      }));
      setPortfolio(rows);
    } catch (err: any) {
      setError(err?.message || "Build failed");
    } finally {
      setBuilding(false);
    }
  }

  // ---- render --------------------------------------------------------------

  const label = { color: "#999", fontSize: 12, marginBottom: 4 } as React.CSSProperties;
  const slider = { width: 600, marginBottom: 12 } as React.CSSProperties;
  const btn = {
    padding: "8px 14px",
    borderRadius: 8,
    border: "1px solid #444",
    background: "#111",
    color: "#ddd",
    cursor: "pointer",
  } as React.CSSProperties;

  return (
    <main style={{ maxWidth: 940, margin: "32px auto", padding: 16 }}>
      <h1 style={{ fontSize: 28, fontWeight: 700, marginBottom: 12 }}>BigTime DFS — Starter</h1>

      <div
        style={{
          marginBottom: 16,
          padding: 10,
          border: "1px dashed #555",
          borderRadius: 8,
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 12,
        }}
      >
        <div>
          <div style={{ fontWeight: 600, fontSize: 13 }}>Slate source:</div>
          <div>
            {"active" in slate && slate.active ? (
              <span
                style={{
                  padding: "2px 8px",
                  background: "#0f4",
                  color: "#021",
                  borderRadius: 6,
                }}
              >
                Uploaded CSV – {slate.pool_size} players – <i>{(slate as any).file}</i> –{" "}
                {new Date((slate as any).updated_at).toLocaleTimeString()}
              </span>
            ) : (
              <span
                style={{
                  padding: "2px 8px",
                  background: "#ffeb99",
                  color: "#111",
                  borderRadius: 6,
                }}
              >
                No slate loaded
              </span>
            )}
          </div>
        </div>

        <label style={{ ...btn, background: "#0b5", borderColor: "#0b5" }}>
          Upload DK CSV
          <input
            ref={fileInputRef}
            type="file"
            accept=".csv"
            onChange={onUploadChange}
            style={{ display: "none" }}
          />
        </label>
      </div>

      <div style={label}>Correlation: {correlation.toFixed(2)}</div>
      <input
        type="range"
        min={0}
        max={1}
        step={0.01}
        value={correlation}
        onChange={(e) => setCorrelation(parseFloat(e.target.value))}
        style={slider}
      />

      <div style={label}>Sim Diversity: {simDiversity.toFixed(2)}</div>
      <input
        type="range"
        min={0}
        max={1}
        step={0.01}
        value={simDiversity}
        onChange={(e) => setSimDiversity(parseFloat(e.target.value))}
        style={slider}
      />

      <div style={label}>Ownership Fade: {ownershipFade.toFixed(2)}</div>
      <input
        type="range"
        min={0}
        max={1}
        step={0.01}
        value={ownershipFade}
        onChange={(e) => setOwnershipFade(parseFloat(e.target.value))}
        style={slider}
      />

      <div style={label}>Uniques per lineup (required different players): {uniques}</div>
      <input
        type="range"
        min={0}
        max={8}
        step={1}
        value={uniques}
        onChange={(e) => setUniques(parseInt(e.target.value))}
        style={{ ...slider, width: 600 }}
      />

      <div style={label}>Max players from same team: {maxTeam}</div>
      <input
        type="range"
        min={1}
        max={8}
        step={1}
        value={maxTeam}
        onChange={(e) => setMaxTeam(parseInt(e.target.value))}
        style={{ ...slider, width: 600 }}
      />

      <div style={{ ...label, marginTop: 10 }}>Preferred stack (min / max): {stackMin} / {stackMax}</div>
      <div style={{ display: "flex", gap: 8, marginBottom: 12 }}>
        <input
          type="number"
          value={stackMin}
          min={0}
          max={8}
          onChange={(e) => setStackMin(parseInt(e.target.value || "0"))}
          style={{ width: 64 }}
        />
        <input
          type="number"
          value={stackMax}
          min={0}
          max={8}
          onChange={(e) => setStackMax(parseInt(e.target.value || "0"))}
          style={{ width: 64 }}
        />
      </div>

      <p style={{ color: "#888", fontSize: 12, marginTop: -6 }}>
        Tip: start with uniques 0–2, team limit 4, stack min 0–2. If a build fails, relax settings.
      </p>

      <div style={{ display: "flex", gap: 10, marginTop: 10 }}>
        <button style={btn} onClick={onBuild} disabled={building}>
          {building ? "Building..." : "Build"}
        </button>

        <a href="/api/export" onClick={(e) => e.preventDefault() /* TBD */} style={btn}>
          Export CSV
        </a>
      </div>

      {error && <p style={{ color: "tomato", marginTop: 12 }}>{error}</p>}

      <p style={{ color: "#666", marginTop: 18 }}>
        API health: <b>{health}</b> • v{apiVersion || "?"}
      </p>

      {portfolio.length > 0 && (
        <table style={{ width: "100%", borderCollapse: "collapse", marginTop: 12 }}>
          <thead>
            <tr>
              <th align="left">ID</th>
              <th align="right">Projection</th>
              <th align="right">Dup Risk</th>
              <th align="right">Top 1% (sim)</th>
              <th align="left">Players</th>
            </tr>
          </thead>
          <tbody>
            {portfolio.map((r, i) => (
              <tr key={i} style={{ borderTop: "1px dashed #333" }}>
                <td>{r.id}</td>
                <td align="right">{r.projection.toFixed(2)}</td>
                <td align="right">{Math.round(r.dup_risk * 100)}%</td>
                <td align="right">{(r.top1p * 100).toFixed(2)}%</td>
                <td>{r.players.join(", ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </main>
  );
}
