import React, { useEffect, useMemo, useState } from "react";

type Player = {
  name: string;
  pos: string;
  team: string;
  salary: number;
  proj: number;
};

type Lineup = {
  id: string;
  projection: number;
  dup_risk?: number;   // 0.0–1.0 (we format to % safely)
  players: Player[];   // now objects, not strings
};

const API = process.env.NEXT_PUBLIC_API_BASE || "http://localhost:8000";

export default function Home() {
  const [contest, setContest] = useState("nfl_classic");
  const [correlation, setCorrelation] = useState(0.6);
  const [sim, setSim] = useState(0.6);
  const [fade, setFade] = useState(0.2);
  const [uniques, setUniques] = useState(0);
  const [teamMax, setTeamMax] = useState(4);
  const [stackMin, setStackMin] = useState(0);
  const [stackMax, setStackMax] = useState(0);

  const [health, setHealth] = useState<null | { ok: boolean; v: string }>(null);
  const [slate, setSlate] = useState<{ ok: boolean; pool?: number; ts?: string } | null>(null);
  const [building, setBuilding] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [portfolio, setPortfolio] = useState<Lineup[]>([]);

  // --- helpers
  const fmtMoney = (v: number) => `$${(v || 0).toLocaleString()}`;
  const fmtPct = (v?: number) => {
    if (typeof v !== "number" || Number.isNaN(v)) return "0%";
    // if server sends 0..1, show percent; if it already sent 0..100, handle both
    const n = v <= 1 ? v * 100 : v;
    return `${Math.round(n)}%`;
  };

  useEffect(() => {
    const load = async () => {
      try {
        const h = await fetch(`${API}/health`).then((r) => r.json());
        const v = await fetch(`${API}/version`).then((r) => r.json());
        setHealth({ ok: !!h.ok, v: v.version || "v?" });

        const s = await fetch(`${API}/slate`).then((r) => r.json());
        if (s && s.ok) {
          setSlate({
            ok: true,
            pool: s.pool_size,
            ts: new Date().toLocaleTimeString(),
          });
        } else {
          setSlate({ ok: false });
        }
      } catch {
        setHealth({ ok: false, v: "v?" });
      }
    };
    load();
  }, []);

  const slateBadge = useMemo(() => {
    if (!slate || !slate.ok) return "No slate loaded";
    return `Uploaded CSV – ${slate.pool} players – ${slate.ts}`;
  }, [slate]);

  const onUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    setError(null);
    const file = e.target.files?.[0];
    if (!file) return;

    try {
      const fd = new FormData();
      fd.append("file", file);
      const res = await fetch(`${API}/ingest-dk`, {
        method: "POST",
        body: fd,
      });
      if (!res.ok) {
        const t = await res.text();
        setError(`Upload failed: ${t}`);
        return;
      }
      const data = await res.json();
      setSlate({
        ok: true,
        pool: data?.pool_size,
        ts: new Date().toLocaleTimeString(),
      });
      setPortfolio([]);
    } catch (err: any) {
      setError(`Upload error: ${err?.message || err}`);
    } finally {
      // reset the file input so the same file can be re-selected
      e.target.value = "";
    }
  };

  const onBuild = async () => {
    setError(null);
    setBuilding(true);
    setPortfolio([]);
    try {
      const res = await fetch(`${API}/build`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          correlation,
          sim_diversity: sim,
          ownership_fade: fade,
          uniques,
          team_limit: teamMax,
          stack_min: stackMin,
          stack_max: stackMax,
          count: 5,
          contest,
        }),
      });
      if (!res.ok) {
        const t = await res.text();
        setError(`Build failed: ${t}`);
        return;
      }
      const out = await res.json();
      setPortfolio(out?.lineups || []);
    } catch (err: any) {
      setError(`Build error: ${err?.message || err}`);
    } finally {
      setBuilding(false);
    }
  };

  return (
    <main style={{ padding: 24, color: "#ddd", fontFamily: "system-ui, sans-serif" }}>
      <h1>BigTime DFS — Starter</h1>

      <p style={{ color: health?.ok ? "#6f6" : "#f66" }}>
        API health: {health?.ok ? "ok" : "down"} • v{health?.v || "?"}
      </p>

      <section style={{ border: "1px solid #2a2a2a", borderRadius: 6, padding: 16, marginBottom: 16 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 12, marginBottom: 8 }}>
          <span style={{ padding: "6px 10px", borderRadius: 4, background: slate?.ok ? "#1c3b1c" : "#3a2a2a", color: slate?.ok ? "#7fdb7f" : "#faa" }}>
            <b>Slate source:</b> {slateBadge}
          </span>
          <label style={{ display: "inline-block" }}>
            <input type="file" accept=".csv" style={{ display: "none" }} onChange={onUpload} />
            <span style={{ background: "#167d39", padding: "8px 12px", borderRadius: 6, cursor: "pointer" }}>Upload DK CSV</span>
          </label>
        </div>

        <div style={{ marginBottom: 8 }}>
          <label>Contest:&nbsp;</label>
          <select value={contest} onChange={(e) => setContest(e.target.value)}>
            <option value="nfl_classic">NFL — Classic</option>
          </select>
        </div>

        {/* Sliders */}
        <Slider label="Correlation" value={correlation} onChange={setCorrelation} />
        <Slider label="Sim Diversity" value={sim} onChange={setSim} />
        <Slider label="Ownership Fade" value={fade} onChange={setFade} />
        <Slider label="Uniques per lineup (required different players)" value={uniques} onChange={setUniques} min={0} max={9} step={1} />
        <Slider label="Max players from same team" value={teamMax} onChange={setTeamMax} min={1} max={9} step={1} />

        <div style={{ marginTop: 8, marginBottom: 12 }}>
          <label>Preferred stack (min / max):&nbsp;</label>
          <input type="number" style={{ width: 60 }} value={stackMin} onChange={(e) => setStackMin(parseInt(e.target.value || "0"))} />&nbsp;
          <input type="number" style={{ width: 60 }} value={stackMax} onChange={(e) => setStackMax(parseInt(e.target.value || "0"))} />
          <div style={{ fontSize: 12, color: "#aaa" }}>Tip: start with uniques 0–2, team limit 4, stack min 0–2. If a build fails, relax settings.</div>
        </div>

        <div style={{ display: "flex", gap: 8 }}>
          <button disabled={building} onClick={onBuild} style={btnStyle}>
            {building ? "Building…" : "Build"}
          </button>
          <a href="/api/export" onClick={(e) => e.preventDefault()} style={{ ...btnStyle, background: "#333" }}>
            Export CSV
          </a>
        </div>

        {error && <p style={{ color: "#f66", marginTop: 12 }}>{error}</p>}
      </section>

      <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 14 }}>
        <thead>
          <tr>
            <Th>ID</Th>
            <Th align="right">Projection</Th>
            <Th align="right">Dup Risk</Th>
            <Th>Players</Th>
          </tr>
        </thead>
        <tbody>
          {portfolio.map((l) => (
            <tr key={l.id} style={{ borderTop: "1px dashed #444" }}>
              <Td>{l.id}</Td>
              <Td align="right">{l.projection?.toFixed(2)}</Td>
              <Td align="right">{fmtPct(l.dup_risk)}</Td>
              <Td>
                {l.players?.map((p, i) => {
                  const bit = `${p.pos} ${p.name} (${p.team || "-"}) ${fmtMoney(p.salary)} • proj ${Number(p.proj || 0).toFixed(1)}`;
                  return (
                    <span key={i}>
                      {bit}
                      {i < l.players.length - 1 ? ", " : ""}
                    </span>
                  );
                })}
              </Td>
            </tr>
          ))}
        </tbody>
      </table>
    </main>
  );
}

function Slider({
  label,
  value,
  onChange,
  min = 0,
  max = 1,
  step = 0.01,
}: {
  label: string;
  value: number;
  onChange: (v: number) => void;
  min?: number;
  max?: number;
  step?: number;
}) {
  return (
    <div style={{ marginBottom: 8 }}>
      <div style={{ fontSize: 13, color: "#bbb" }}>{label}: {typeof value === "number" ? value.toFixed(step >= 1 ? 0 : 2) : value}</div>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        style={{ width: 500 }}
      />
    </div>
  );
}

const btnStyle: React.CSSProperties = {
  background: "#2a2a2a",
  color: "#eee",
  border: "1px solid #444",
  borderRadius: 6,
  padding: "8px 12px",
  cursor: "pointer",
};

function Th({ children, align = "left" }: { children: React.ReactNode; align?: "left" | "right" | "center" }) {
  return <th style={{ textAlign: align, padding: "6px 8px", color: "#aaa", fontWeight: 600 }}>{children}</th>;
}
function Td({ children, align = "left" }: { children: React.ReactNode; align?: "left" | "right" | "center" }) {
  return <td style={{ textAlign: align, padding: "8px" }}>{children}</td>;
}
