import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Badge, Card, Empty, ago, ms, pct, usd } from "../components/ui";
import { useSimulations } from "../hooks/queries";
import { api } from "../services/api";

export default function SimulationLab() {
  const { pid } = useParams();
  const { data } = useSimulations(pid, true);
  const [sel, setSel] = useState<string[]>([]);
  const nav = useNavigate();
  const qc = useQueryClient();
  const toggle = (id: string) => setSel((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s.slice(-1), id]));
  return (
    <div className="page">
      <div className="page-h">
        <h2>Simulation Lab</h2>
        <div className="row gap">
          <button className="btn" disabled={sel.length !== 2} onClick={() => nav(`/p/${pid}/compare?a=${sel[0]}&b=${sel[1]}`)}>Compare selected ({sel.length}/2)</button>
          <Link className="btn primary" to={`/p/${pid}/studio`}>New run from Studio</Link>
        </div>
      </div>
      <Card>
        {!data?.length ? <Empty>No simulations yet. Open an architecture in the Studio and press Run.</Empty> : (
          <table className="table">
            <thead><tr><th /><th>Run</th><th>Architecture</th><th>Status</th><th>Mode</th><th className="r">Throughput</th><th className="r">p50</th><th className="r">p99</th><th className="r">Errors</th><th className="r">Cost/h</th><th>Started</th><th /></tr></thead>
            <tbody>
              {data.map((r) => (
                <tr key={r.id} className={sel.includes(r.id) ? "selected" : ""}>
                  <td><input type="checkbox" checked={sel.includes(r.id)} disabled={r.status !== "completed"} onChange={() => toggle(r.id)} /></td>
                  <td><Link to={`/p/${pid}/runs/${r.id}`}>{r.name || r.id.slice(0, 8)}</Link><div className="muted small">seed {r.random_seed} · {r.configuration?.duration_s}s</div></td>
                  <td>{r.architecture_name} <span className="muted">v{r.version_number}</span></td>
                  <td><Badge tone={r.status === "completed" ? "good" : r.status === "failed" ? "bad" : r.status === "running" ? "info" : ""}>
                    {r.status}{r.status === "running" ? ` ${Math.round(r.progress * 100)}%` : ""}</Badge>
                    {r.error && <div className="bad small" title={r.error}>{r.error.slice(0, 60)}</div>}</td>
                  <td>{r.execution_mode}</td>
                  <td className="r">{r.summary ? `${r.summary.throughput_rps.toFixed(1)}/s` : "–"}</td>
                  <td className="r">{ms(r.summary?.latency_ms.p50)}</td>
                  <td className="r">{ms(r.summary?.latency_ms.p99)}</td>
                  <td className="r">{r.summary ? pct(r.summary.error_rate, 2) : "–"}</td>
                  <td className="r">{usd(r.hourly_cost)}</td>
                  <td className="muted small">{ago(r.created_at)}</td>
                  <td>{["running", "queued", "paused"].includes(r.status)
                    ? <button className="btn tiny danger" onClick={() => api.cancel(r.id)}>Stop</button>
                    : <button className="btn tiny ghost" title="Delete run" onClick={async () => { await api.deleteSimulation(r.id); qc.invalidateQueries({ queryKey: ["simulations", pid] }); }}>✕</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}
