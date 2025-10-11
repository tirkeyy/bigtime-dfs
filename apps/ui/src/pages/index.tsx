import React, { useEffect, useState, useRef } from "react";

type Lineup = {
  id: string;
  projection: number;
  dupRisk: number;
  top1p: number;
  players: string[];
};

type BuildResponse = {
  version: string;
  data_source: {
    active: boolean;
    source: string | null;
    pool_size: number;
    slate_id: string | null;
    file: string | null;
    updated_at: string | null;
  };
  params: any;
  portfolio: Lineup[];
};

export default function Home() {
  const [apiVersion, setApiVersion] = useState<string>("");
  const [health, setHealth] = useState<string>("unknown");

  const [correlation, setCorrelation] = useState(0.6);
  const [simDiversity, setSimDiversity] = useState(0.6);
  const [ownershipFade, setOwnershipFade] = useState(0.2);

  // Extra lineup controls
  const [uniques, setUniques] = useState(0);
  const [teamLimit, setTeamLimit] = useState(4);
  const [stackMin, setStackMin] = useState(0);
  const [stackMax, setStackMax] = useState(0);

  const [building, setBuilding] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [slate, setSlate] = useState<{
    active: boolean;
    source: string | null;
    pool_size: number;
    slate_id: string | null;
    file: string | null;
    updated_at: string | null;
  } | null>(null);

  const [portfolio, setPortfolio] = useState<Lineup[]>([]);
  const fileInputRef = useRef<HTMLInputElement>(null);

  async function refreshHealth() {
    try {
      const h = await fetch("/api/health").then((r) => r.json());
      setHealth(h?.ok ? "ok" : "down");
    } catch {
      setHealth("down");
    }
    try {
      const v = await fetch("/api/version").then((r) => r.json());
      setApiVersion(v?.version || "");
    } catch {
      setApiVersion("");
    }
  }

  async function refreshSlate() {
    try {
      const s = await fetch("/api/slate").then((r) => {
        if (r.status === 404) return null;
        return r.json();
      });
      if (s) {
        setSlate({
          active: true,
          source: s.source,
          pool_size: s.pool_size,
          file: s.file,
          slate_id: s.slate_id,
          updated_at: s.updated_at,
        });
      } else {
        setSlate(null);
      }
    } catch {
      setSlate(null);
    }
  }

  useEffect(() => {
    refreshHealth();
    refreshSlate();
  }, []);

  function fmtTime(iso?: string | null) {
    if (!iso) return "";
    try {
      const d = new Date(iso);
      return d.toLocaleString();
    } catch {
      return iso;
    }
  }

  // ------------------------
  // Upload DK CSV
  // ------------------------
  async function onUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;

    setError(null);
    const fd = new FormData();
    fd.append("file", file);
    try {
      // Proxy route -> FastAPI
      const r = await fetch("/api/ingest-dk", {
        method: "POST",
        body: fd,
      });
      if (!r.ok) {
        const msg = await r.text();
        setError(msg || "Upload failed");
        return;
      }
      await refreshSlate();
    } catch (err: any) {
      setError(err?.message || "Upload failed");
    } finally {
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  }

  // ------------------------
  // Build
  // ------------------------
  async function onBuild() {
    if (!slate?.active) {
      setError("Upload a DK players CSV to enable building.");
      return;
    }
    setError(null);
    setBuilding(true);
    try {
      const body = {
        correlation,
        sim_diversity: simDiversity,
        ownership_fade: ownershipFade,
        uniques,
        team_limit: teamLimit,
        stack_min: stackMin,
        stack_max: stackMax,
      };
      const res = await fetch("/api/build", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!res.ok) {
        const msg = await res.text();
        setError(msg || `Build failed: ${res.status}`);
        return;
      }
      const data: BuildResponse = await res.json();
      setPortfolio(data.portfolio || []);
    } catch (err: any) {
      setError(err?.message || "Build failed");
    } finally {
      setBuilding(false);
    }
  }

  // ------------------------
  // Export CSV
  // ------------------------
  async function onExportCSV() {
    if (!slate?.active) {
      setError("Upload a DK players CSV first.");
      return;
    }
    setError(null);
    setExporting(true);
    try {
      const body = {
        correlation,
        sim_diversity: simDiversity,
        ownership_fade: ownershipFade,
        uniques,
        team_limit: teamLimit,
        stack_min: stackMin,
        stack_max: stackMax,
      };
      const res = await fetch("/api/export", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!res.ok) throw new Error(`Export failed: ${res.status}`);

      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "lineups.csv";
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (err: any) {
      setError(err?.message || "Export failed");
    } finally {
      setExporting(false);
    }
  }

  return (
    <main style={{ maxWidth: 1000, margin: "40px auto", padding: 16, fontFamily: "ui-sans-serif, system-ui" }}>
      <h1 style={{ fontSize: 28, fontWeight: 700, marginBottom: 8 }}>
        BigTime DFS — Starter
      </h1>
      <p style={{ color: "#666", marginBottom: 8 }}>
        API health: <b>{health}</b> {apiVersion ? `· v${apiVersion}` : ""}
      </p>

      <div style={{ marginBottom: 16, padding: 10, border: "1px dashed #bbb", borderRadius: 8, display: "flex", alignItems: "center", justifyContent: "space-between" }}>
        <div>
          <div style={{ fontWeight: 600 }}>Slate source:</div>
          <div>
            {slate ? (
              <span style={{ padding: "2px 8px", background: "#e6ffd6", border: "1px solid #58c162", borderRadius: 6 }}>
                Uploaded CSV - {slate.pool_size} players · {slate.file ?? ""} · {fmtTime(slate.updated_at)}
              </span>
            ) : (
              <span style={{ padding: "2px 8px", background: "#fff6be", border: "1px solid #ffe58f", borderRadius: 6 }}>
                No slate loaded
              </span>
            )}
          </div>
        </div>
        <div>
          <input
            ref={fileInputRef}
            type="file"
            accept=".csv"
            onChange={onUpload}
            style={{ display: "none" }}
          />
          <button
            onClick={() => fileInputRef.current?.click()}
            style={{
              padding: "8px 14px",
              borderRadius: 8,
              border: "1px solid #0a5",
              background: "#0b5",
              color: "white",
              cursor: "pointer",
            }}
          >
            Upload DK CSV
          </button>
        </div>
      </div>

      {/* Sliders */}
      <div style={{ marginTop: 10 }}>
        <label>Correlation: {correlation.toFixed(2)}</label>
        <input
          type="range"
          min={0} max={1} step={0.01}
          value={correlation}
          onChange={(e) => setCorrelation(parseFloat(e.target.value))}
          style={{ width: 640 }}
        />
      </div>

      <div style={{ marginTop: 10 }}>
        <label>Sim Diversity: {simDiversity.toFixed(2)}</label>
        <input
          type="range"
          min={0} max={1} step={0.01}
          value={simDiversity}
          onChange={(e) => setSimDiversity(parseFloat(e.target.value))}
          style={{ width: 640 }}
        />
      </div>

      <div style={{ marginTop: 10 }}>
        <label>Ownership Fade: {ownershipFade.toFixed(2)}</label>
        <input
          type="range"
          min={0} max={1} step={0.01}
          value={ownershipFade}
          onChange={(e) => setOwnershipFade(parseFloat(e.target.value))}
          style={{ width: 640 }}
        />
      </div>

      <div style={{ marginTop: 16 }}>
        <label>Uniques per lineup (required different players): {uniques}</label>
        <input
          type="range"
          min={0} max={5} step={1}
          value={uniques}
          onChange={(e) => setUniques(parseInt(e.target.value || "0", 10))}
          style={{ width: 640 }}
        />
      </div>

      <div style={{ marginTop: 16 }}>
        <label>Max players from same team: {teamLimit}</label>
        <input
          type="range"
          min={2} max={8} step={1}
          value={teamLimit}
          onChange={(e) => setTeamLimit(parseInt(e.target.value || "4", 10))}
          style={{ width: 640 }}
        />
      </div>

      <div style={{ marginTop: 16 }}>
        <label>Preferred stack (min / max): {stackMin} / {stackMax}</label>
        <div style={{ display: "flex", gap: 8 }}>
          <input
            type="number"
            min={0} max={5}
            value={stackMin}
            onChange={(e) => setStackMin(parseInt(e.target.value || "0", 10))}
            style={{ width: 72 }}
          />
          <input
            type="number"
            min={0} max={5}
            value={stackMax}
            onChange={(e) => setStackMax(parseInt(e.target.value || "0", 10))}
            style={{ width: 72 }}
          />
        </div>
        <div style={{ fontSize: 12, opacity: 0.7, marginTop: 6 }}>
          Tip: start with uniques 0–2, team limit 4, stack min 0–2. If a build fails, relax settings.
        </div>
      </div>

      <div style={{ display: "flex", gap: 12, marginTop: 16 }}>
        <button
          disabled={building}
          onClick={onBuild}
          style={{ padding: "8px 18px", borderRadius: 8, border: "1px solid #555", background: "#222", color: "#eee" }}
        >
          {building ? "Building..." : "Build"}
        </button>
        <button
          disabled={exporting}
          onClick={onExportCSV}
          style={{ padding: "8px 18px", borderRadius: 8, border: "1px solid #555", background: "#222", color: "#eee" }}
        >
          {exporting ? "Exporting..." : "Export CSV"}
        </button>
      </div>

      {!slate?.active && (
        <p style={{ color: "#d4a500", marginTop: 12 }}>
          Upload a DK players CSV to enable building.
        </p>
      )}
      {error && <p style={{ color: "#e55", marginTop: 10 }}>{error}</p>}

      {/* Results table */}
      {portfolio.length > 0 && (
        <table style={{ width: "100%", marginTop: 20, borderCollapse: "collapse" }}>
          <thead>
            <tr style={{ borderBottom: "1px solid #444" }}>
              <th style={{ textAlign: "left", padding: 8 }}>ID</th>
              <th style={{ textAlign: "right", padding: 8 }}>Projection</th>
              <th style={{ textAlign: "right", padding: 8 }}>Dup Risk</th>
              <th style={{ textAlign: "right", padding: 8 }}>Top 1% (sim)</th>
              <th style={{ textAlign: "left", padding: 8 }}>Players</th>
            </tr>
          </thead>
          <tbody>
            {portfolio.map((lu) => (
              <tr key={lu.id} style={{ borderBottom: "1px solid #333" }}>
                <td style={{ padding: 8 }}>{lu.id}</td>
                <td style={{ padding: 8, textAlign: "right" }}>{lu.projection.toFixed(2)}</td>
                <td style={{ padding: 8, textAlign: "right" }}>{(lu.dupRisk * 100).toFixed(0)}%</td>
                <td style={{ padding: 8, textAlign: "right" }}>{(lu.top1p * 100).toFixed(1)}%</td>
                <td style={{ padding: 8 }}>{lu.players.join(", ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </main>
  );
}
