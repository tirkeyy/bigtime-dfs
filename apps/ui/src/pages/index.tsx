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
  dup_risk?: number | null;
  // API may send a single string OR an array of Player objects; support both
  players: string | Player[];
};

const API = process.env.NEXT_PUBLIC_API_BASE || "http://localhost:8000";
const DK_CAP = 50000;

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

  const fmtMoney = (v: number) => `$${(v || 0).toLocaleString()}`;
  const fmtPct = (v?: number | null) => {
    if (typeof v !== "number" || Number.isNaN(v)) return "—";
    const n = v <= 1 ? v * 100 : v;
    return `${Math.round(n)}%`;
  };

  useEffect(() => {
    const load = async () => {
      try {
        const h = await fetch(`${API}/health`).then((r) => r.json());
        const v = await fetch(`${API}/version`).then((r) => r.json());
        setHealth({ ok: !!h.ok, v: v?.version || "v?" });

        const s = await fetch(`${API}/slate`).then((r) => r.json());
        if (s && s.ok) {
          setSlate({
            ok: true,
            pool: s.pool_size ?? s.pool ?? 0,
            ts: s.state_id ? new Date(String(s.state_id)).toLocaleTimeString() : undefined,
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
    const timeBit = slate.ts ? ` – ${slate.ts}` : "";
    return `Uploaded CSV – ${slate.pool ?? 0} players${timeBit}`;
  }, [slate]);

  const onUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    setError(null);
    const file = e.target.files?.[0];
    if (!file) return;

    try {
      const fd = new FormData();
      fd.append("file", file);
      const res = await fetch(`${API}/ingest-dk`, { method: "POST", body: fd });
      if (!res.ok) {
        const t = await res.text();
        setError(`Upload failed: ${t}`);
        return;
      }
      const data = await res.json();
      setSlate({
        ok: true,
        pool: data?.pool_size ?? 0,
        ts: new Date().toLocaleTimeString(),
      });
      setPortfolio([]);
    } catch (err: any) {
      setError(`Upload error: ${err?.message || err}`);
    } finally {
      e.target.value = ""; // allow re-selecting the same file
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
        let msg = await res.text();
        try {
          const j = JSON.parse(msg);
          if (j?.detail?.message) msg = j.detail.message;
        } catch {}
        setError(`Build failed: ${msg}`);
        return;
      }

      const out = await res.json();
      const rows: unknown =
        out?.lineups ?? out?.rows ?? out?.data ?? out?.result ?? [];
      setPortfolio(Array.isArray(rows) ? (rows as Lineup[]) : []);
    } catch (err: any) {
      setError(`Build error: ${err?.message || err}`);
    } finally {
      setBuilding(false);
    }
  };

  // ---------- presentation helpers ----------
  const chip: React.CSSProperties = {
    display: "inline-block",
    padding: "2px 8px",
    borderRadius: 999,
    fontSize: 12,
    background: "#262626",
    border: "1px solid #3a3a3a",
    marginRight: 8,
    minWidth: 34,
    textAlign: "center",
  };

  const normalizePlayers = (players: string | Player[]): Player[] => {
    if (Array.isArray(players)) return players;
    // Try to parse lines like: "DST Jaguars (JAX) $2,800 - proj 10.6"
    return players.split(", ").map((s) => {
      const m = s.match(/^(\w+)\s+(.*?)\s+\((.*?)\)\s+\$(\d[\d,]*)\s+.*proj\s+([\d.]+)/i);
      return {
        pos: m?.[1] || "",
        name: m?.[2] || s,
        team: m?.[3] || "",
        salary: m ? Number(m[4].replace(/[^\d]/g, "")) : 0,
        proj: m ? Number(m[5]) : 0,
      };
    });
  };

  const totalSalary = (l: Lineup) => normalizePlayers(l.players).reduce((s, p) => s + (p.salary || 0), 0);

  const CapBar = ({ used }: { used: number }) => {
    const pct = Math.min(100, Math.round((used / DK_CAP) * 100));
    return (
      <div style={{ width: 160 }}>
        <div style={{ height: 8, background: "#1a1a1a", border: "1px solid #333", borderRadius: 4, overflow: "hidden" }}>
          <div style={{ width: `${pct}%`, height: "100%", background: "#3f8a3f" }} />
        </div>
        <div style={{ fontSize: 12, color: "#aaa", marginTop: 4, display: "flex", justifyContent: "space-between" }}>
          <span>{fmtMoney(used)}</span>
          <span>{fmtMoney(DK_CAP)} ({pct}%)</span>
        </div>
      </div>
    );
  };

  // ---------- UI ----------
  return (
    <main style={{ padding: 24, color: "#ddd", fontFamily: "system-ui, sans-serif", maxWidth: 1280, margin: "0 auto" }}>
      <h1 style={{ marginBottom: 8 }}>BigTime DFS - Alpha 1.1-dev</h1>

      <p style={{ color: health?.ok ? "#6f6" : "#f66", marginTop: 0, marginBottom: 16 }}>
        API health: {health?.ok ? "ok" : "down"} • v{health?.v || "?"}
      </p>

      <section style={{ border: "1px solid #2a2a2a", borderRadius: 10, padding: 16, marginBottom: 16, background: "#0f0f0f" }}>
        <div style={{ display: "flex", alignItems: "center", gap: 12, marginBottom: 12, flexWrap: "wrap" }}>
          <span
            style={{
              padding: "6px 10px",
              borderRadius: 6,
              background: slate?.ok ? "#163116" : "#3a2a2a",
              color: slate?.ok ? "#83e683" : "#f7b0b0",
              border: "1px solid " + (slate?.ok ? "#204d20" : "#4a2e2e"),
            }}
          >
            <b>Slate:</b> {slateBadge}
          </span>

          <div style={{ display: "flex", gap: 10 }}>
            <div>
              <label style={{ fontSize: 12, color: "#aaa" }}>Contest</label><br />
              <select value={contest} onChange={(e) => setContest(e.target.value)} style={selectStyle}>
                <option value="nfl_classic">NFL — Classic</option>
              </select>
            </div>

            <label style={{ alignSelf: "flex-end" }}>
              <input type="file" accept=".csv" style={{ display: "none" }} onChange={onUpload} />
              <span style={{ ...btnStyle, background: "#167d39" }}>Upload DK CSV</span>
            </label>
          </div>
        </div>

        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(280px,1fr))", gap: 12 }}>
          <Slider label="Correlation" value={correlation} onChange={setCorrelation} />
          <Slider label="Sim Diversity" value={sim} onChange={setSim} />
          <Slider label="Ownership Fade" value={fade} onChange={setFade} />
          <Slider label="Uniques / lineup" value={uniques} onChange={setUniques} min={0} max={9} step={1} />
          <Slider label="Max players same team" value={teamMax} onChange={setTeamMax} min={1} max={9} step={1} />
          <div>
            <div style={{ fontSize: 13, color: "#bbb", marginBottom: 6 }}>Preferred stack (min / max)</div>
            <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
              <input type="number" style={numStyle} value={stackMin} onChange={(e) => setStackMin(parseInt(e.target.value || "0"))} />
              <span style={{ color: "#777" }}>/</span>
              <input type="number" style={numStyle} value={stackMax} onChange={(e) => setStackMax(parseInt(e.target.value || "0"))} />
            </div>
            <div style={{ fontSize: 12, color: "#888", marginTop: 6 }}>
              Tip: start with uniques 0–2, team limit 4, stack min 0–2. If a build fails, relax settings.
            </div>
          </div>
        </div>

        <div style={{ display: "flex", gap: 8, marginTop: 12 }}>
          <button disabled={building} onClick={onBuild} style={btnStyle}>
            {building ? "Building…" : "Build"}
          </button>
          <a href="/api/export" onClick={(e) => e.preventDefault()} style={{ ...btnStyle, background: "#333" }}>
            Export CSV
          </a>
        </div>

        {error && <p style={{ color: "#f66", marginTop: 12 }}>{error}</p>}
      </section>

      {/* Lineup Grid */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(420px, 1fr))",
          gap: 12,
        }}
      >
        {portfolio.map((l) => {
          const players = normalizePlayers(l.players);
          const sal = totalSalary(l);

          return (
            <div
              key={l.id}
              style={{
                border: "1px solid #242424",
                background: "#111",
                borderRadius: 10,
                padding: 14,
              }}
            >
              {/* Card header */}
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 8 }}>
                <div style={{ display: "flex", alignItems: "baseline", gap: 12 }}>
                  <span style={{ fontWeight: 700, letterSpacing: 0.3 }}>#{l.id}</span>
                  <span style={{ color: "#aaa", fontSize: 12 }}>Projection</span>
                  <span style={{ fontWeight: 700 }}>{typeof l.projection === "number" ? l.projection.toFixed(2) : l.projection}</span>
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: 16 }}>
                  <div style={{ fontSize: 12, color: "#aaa" }}>
                    Dup Risk: <b style={{ color: "#ddd" }}>{fmtPct(l.dup_risk)}</b>
                  </div>
                  <CapBar used={sal} />
                </div>
              </div>

              {/* Players grid */}
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "1fr 1fr",
                  gap: 8,
                }}
              >
                {players.map((p, i) => (
                  <div key={i} style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
                    <span style={chip}>{p.pos}</span>
                    <div style={{ whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
                      <strong>{p.name}</strong>{" "}
                      <span style={{ color: "#aaa" }}>({p.team || "-"})</span>
                      <span style={{ color: "#888" }}> · {fmtMoney(p.salary)}</span>
                      <span style={{ color: "#888" }}> · proj {Number(p.proj || 0).toFixed(1)}</span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          );
        })}
      </div>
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
    <div>
      <div style={{ fontSize: 13, color: "#bbb", marginBottom: 6 }}>
        {label}: {typeof value === "number" ? value.toFixed(step >= 1 ? 0 : 2) : value}
      </div>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        style={{ width: "100%" }}
      />
    </div>
  );
}

const btnStyle: React.CSSProperties = {
  background: "#2a2a2a",
  color: "#eee",
  border: "1px solid #444",
  borderRadius: 8,
  padding: "8px 14px",
  cursor: "pointer",
  lineHeight: 1.2,
};

const selectStyle: React.CSSProperties = {
  background: "#151515",
  color: "#eee",
  border: "1px solid #333",
  borderRadius: 6,
  padding: "6px 10px",
};

const numStyle: React.CSSProperties = {
  width: 64,
  background: "#151515",
  color: "#eee",
  border: "1px solid #333",
  borderRadius: 6,
  padding: "6px 8px",
};
