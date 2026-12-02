import { useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { IconCompare, IconPlay, IconStop, IconTrash } from "../components/Icons";
import { Badge, Card, Empty, Segmented, TableWrap, ago, ms, pct, usd } from "../components/ui";
import { useSimulations } from "../hooks/queries";
import { api } from "../services/api";

export default function SimulationLab() {
  const { pid } = useParams();
  const { data } = useSimulations(pid, true);
  const [sel, setSel] = useState<string[]>([]);
  const [filter, setFilter] = useState("all");
  const nav = useNavigate();
  const qc = useQueryClient();

  const toggle = (id: string) =>
    setSel((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s.slice(-1), id]));

  const rows = useMemo(() => {
    if (!data) return [];
    if (filter === "all") return data;
    return data.filter((r) => r.status === filter);
  }, [data, filter]);

  return (
    <div className="page">
      <header className="page-h">
        <div>
          <h1 className="page-title">Simulation Lab</h1>
          <p className="page-sub">Review historical runs, inspect latency and throughput metrics, or compare two experiments side by side.</p>
        </div>
        <div className="row gap wrap">
          <button
            type="button"
            className="btn"
            disabled={sel.length !== 2}
            onClick={() => nav(`/p/${pid}/compare?a=${sel[0]}&b=${sel[1]}`)}
          >
            <IconCompare size={14} /> Compare ({sel.length}/2)
          </button>
          <Link className="btn primary" to={`/p/${pid}/studio`}>
            <IconPlay size={13} /> New run in Studio
          </Link>
        </div>
      </header>

      {!!data?.length && (
        <div className="row between gap wrap mb">
          <Segmented
            small
            value={filter}
            onChange={setFilter}
            options={[
              { id: "all", label: `All (${data.length})` },
              { id: "completed", label: "Completed" },
              { id: "running", label: "Running" },
              { id: "failed", label: "Failed" },
            ]}
          />
          {sel.length > 0 && (
            <span className="muted small">
              {sel.length === 1 ? "Select one more completed run to compare." : "Ready to compare selected runs."}
            </span>
          )}
        </div>
      )}

      <Card>
        {!data?.length ? (
          <Empty>No simulations yet. Open an architecture in Studio and run an experiment.</Empty>
        ) : !rows.length ? (
          <Empty>No simulations match this filter.</Empty>
        ) : (
          <TableWrap>
            <table className="table">
              <thead>
                <tr>
                  <th style={{ width: 32 }} />
                  <th>Run</th>
                  <th>Architecture</th>
                  <th>Status</th>
                  <th>Mode</th>
                  <th className="r">Throughput</th>
                  <th className="r">p50</th>
                  <th className="r">p99</th>
                  <th className="r">Errors</th>
                  <th className="r">Cost / h</th>
                  <th>Started</th>
                  <th style={{ width: 44 }} />
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id} className={sel.includes(r.id) ? "selected" : ""}>
                    <td>
                      <input
                        type="checkbox"
                        checked={sel.includes(r.id)}
                        disabled={r.status !== "completed"}
                        aria-label={`Select ${r.name || r.id}`}
                        onChange={() => toggle(r.id)}
                      />
                    </td>
                    <td className="cell-wide">
                      <Link className="fw500" to={`/p/${pid}/runs/${r.id}`}>{r.name || r.id.slice(0, 8)}</Link>
                      <div className="muted small">seed {r.random_seed} · {r.configuration?.duration_s}s</div>
                    </td>
                    <td className="cell-wide">
                      <span>{r.architecture_name}</span> <span className="muted small">v{r.version_number}</span>
                    </td>
                    <td>
                      <Badge
                        dot
                        tone={r.status === "completed" ? "good" : r.status === "failed" ? "bad" : r.status === "running" ? "info" : ""}
                      >
                        {r.status}{r.status === "running" ? ` ${Math.round(r.progress * 100)}%` : ""}
                      </Badge>
                      {r.error && <div className="bad small" title={r.error}>{r.error.slice(0, 56)}</div>}
                    </td>
                    <td className="muted">{r.execution_mode}</td>
                    <td className="r">{r.summary ? `${r.summary.throughput_rps.toFixed(1)}/s` : "–"}</td>
                    <td className="r">{ms(r.summary?.latency_ms.p50)}</td>
                    <td className="r">{ms(r.summary?.latency_ms.p99)}</td>
                    <td className="r">{r.summary ? pct(r.summary.error_rate, 2) : "–"}</td>
                    <td className="r">{usd(r.hourly_cost)}</td>
                    <td className="muted small">{ago(r.created_at)}</td>
                    <td className="r">
                      {["running", "queued", "paused"].includes(r.status) ? (
                        <button type="button" className="icon-btn danger" title="Stop run" onClick={() => api.cancel(r.id)}>
                          <IconStop size={14} />
                        </button>
                      ) : (
                        <button
                          type="button"
                          className="icon-btn danger"
                          title="Delete run"
                          onClick={async () => {
                            await api.deleteSimulation(r.id);
                            qc.invalidateQueries({ queryKey: ["simulations", pid] });
                          }}
                        >
                          <IconTrash size={14} />
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableWrap>
        )}
      </Card>
    </div>
  );
}
