import { useEffect, useState } from "react";

type BuildParams = {
  correlation: number;
  sim_diversity: number;
  ownership_fade: number;
};

type PortfolioLineup = {
  id: string;
  projection: number;
  dupRisk: number;
  top1p: number;
  players: string[];
};

type BuildResponse = {
  version: string;
  params: BuildParams;
  portfolio: PortfolioLineup[];
};

export default function Home() {
  const [health, setHealth] = useState<string>("checking...");
  const [apiVersion, setApiVersion] = useState<string>("");
  const [correlation, setCorrelation] = useState<number>(0.6);
  const [simDiversity, setSimDiversity] = useState<number>(0.6);
  const [ownershipFade, setOwnershipFade] = useState<number>(0.2);
  const [loading, setLoading] = useState<boolean>(false);
  const [exporting, setExporting] = useState<boolean>(false);
  const [portfolio, setPortfolio] = useState<PortfolioLineup[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch("/api/health")
      .then((r) => r.json())
      .then((d) => setHealth(d.status || JSON.stringify(d)))
      .catch(() => setHealth("error"));

    fetch("/api/version")
      .then((r) => r.json())
      .then((d) => setApiVersion(d.api ?? ""))
      .catch(() => setApiVersion(""));
  }, []);

  async function build() {
    setLoading(true);
    setError(null);
    try {
      const body: BuildParams = {
        correlation,
        sim_diversity: simDiversity,
        ownership_fade: ownershipFade,
      };
      const res = await fetch("/api/build", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!res.ok) throw new Error(`Build failed: ${res.status}`);
      const data: BuildResponse = await res.json();
      setPortfolio(data.portfolio || []);
    } catch (e: any) {
      setError(e.message ?? "Build failed");
      setPortfolio(null);
    } finally {
      setLoading(false);
    }
  }

  async function exportCSV() {
    setExporting(true);
    setError(null);
    try {
      const body: BuildParams = {
        correlation,
        sim_diversity: simDiversity,
        ownership_fade: ownershipFade,
      };
      const res = await fetch("/api/export", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!res.ok) throw new Error(`Export failed: ${res.status}`);
      const text = await res.text();
      const blob = new Blob([text], { type: "text/csv;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "portfolio.csv";
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (e: any) {
      setError(e.message ?? "Export failed");
    } finally {
      setExporting(false);
    }
  }

  const btnStyle: React.CSSProperties = { padding: "10px 16px", borderRadius: 8, border: "1px solid #ccc", background: "#111", color: "white", width: 180 };

  return (
    <main style={{ maxWidth: 900, margin: "40px auto", padding: 16, fontFamily: "ui-sans-serif, system-ui" }}>
      <h1 style={{ fontSize: 28, fontWeight: 700, marginBottom: 8 }}>BigTime DFS — Starter</h1>
      <p style={{ color: "#666", marginBottom: 8 }}>API health: <b>{health}</b>{apiVersion ? ` · v${apiVersion}` : ""}</p>

      <section style={{ display: "grid", gap: 20, marginBottom: 28 }}>
        <div>
          <label>Correlation: {correlation.toFixed(2)}</label>
          <input type="range" min={0} max={1} step={0.01}
            value={correlation}
            onChange={(e) => setCorrelation(parseFloat(e.target.value))}
            style={{ width: "100%" }}
          />
        </div>
        <div>
          <label>Sim Diversity: {simDiversity.toFixed(2)}</label>
          <input type="range" min={0} max={1} step={0.01}
            value={simDiversity}
            onChange={(e) => setSimDiversity(parseFloat(e.target.value))}
            style={{ width: "100%" }}
          />
        </div>
        <div>
          <label>Ownership Fade: {ownershipFade.toFixed(2)}</label>
          <input type="range" min={0} max={1} step={0.01}
            value={ownershipFade}
            onChange={(e) => setOwnershipFade(parseFloat(e.target.value))}
            style={{ width: "100%" }}
          />
        </div>

        <div style={{ display: "flex", gap: 12 }}>
          <button onClick={build} disabled={loading} style={btnStyle}>
            {loading ? "Building..." : "Build"}
          </button>
          <button onClick={exportCSV} disabled={exporting} style={btnStyle}>
            {exporting ? "Exporting..." : "Export CSV"}
          </button>
        </div>
      </section>

      {error && <p style={{ color: "crimson" }}>{error}</p>}

      {portfolio && (
        <table style={{ width: "100%", borderCollapse: "collapse" }}>
          <thead>
            <tr>
              <th style={{ textAlign: "left", borderBottom: "1px solid #ddd", padding: 8 }}>ID</th>
              <th style={{ textAlign: "right", borderBottom: "1px solid #ddd", padding: 8 }}>Projection</th>
              <th style={{ textAlign: "right", borderBottom: "1px solid #ddd", padding: 8 }}>Dup Risk</th>
              <th style={{ textAlign: "right", borderBottom: "1px solid #ddd", padding: 8 }}>Top 1% (sim)</th>
              <th style={{ textAlign: "left", borderBottom: "1px solid #ddd", padding: 8 }}>Players</th>
            </tr>
          </thead>
          <tbody>
            {portfolio.map((lu) => (
              <tr key={lu.id}>
                <td style={{ padding: 8 }}>{lu.id}</td>
                <td style={{ padding: 8, textAlign: "right" }}>{lu.projection.toFixed(2)}</td>
                <td style={{ padding: 8, textAlign: "right" }}>{(lu.dupRisk*100).toFixed(0)}%</td>
                <td style={{ padding: 8, textAlign: "right" }}>{(lu.top1p*100).toFixed(1)}%</td>
                <td style={{ padding: 8 }}>{lu.players.join(", ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </main>
  );
}
