import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { IconCheck, IconPlay, IconX } from "../components/Icons";
import { Badge, Card, Modal, Spinner, TableWrap, usd } from "../components/ui";
import { useSimulations } from "../hooks/queries";
import { api } from "../services/api";

const LEVEL_TONE: Record<string, string> = { beginner: "good", intermediate: "warn", advanced: "bad" };

function fmtGoal(g: any) {
  const m = g.metric.replace("component:", "").replace(/_/g, " ");
  return `${m} ${g.op} ${g.value}`;
}

export default function Challenges() {
  const { pid } = useParams();
  const nav = useNavigate();
  const { data } = useQuery({ queryKey: ["challenges"], queryFn: api.challenges });
  const { data: sims } = useSimulations(pid);
  const completedSims = (sims ?? []).filter((s) => s.status === "completed");
  const [evalFor, setEvalFor] = useState<any | null>(null);
  const [selectedRun, setSelectedRun] = useState("");
  const [res, setRes] = useState<any | null>(null);
  const [board, setBoard] = useState<any[] | null>(null);

  useEffect(() => {
    if (evalFor && !selectedRun && completedSims.length) {
      setSelectedRun(completedSims[0].id);
    }
  }, [evalFor, completedSims.length]);

  if (!data) return <div className="page"><Spinner /></div>;

  return (
    <div className="page">
      <header className="page-h">
        <div>
          <h1 className="page-title">Challenges</h1>
          <p className="page-sub">
            Start from a fixed topology and workload, iterate until every objective passes, then submit a run. Higher scores reward lower-cost passing designs.
          </p>
        </div>
      </header>

      <div className="grid3">
        {data.map((c) => (
          <Card
            key={c.id}
            title={c.title}
            className="challenge-card"
            actions={<Badge tone={LEVEL_TONE[c.level]}>{c.level}</Badge>}
          >
            <p className="muted small">{c.summary}</p>
            <div className="goal-list">
              {c.goals.map((g: any, i: number) => (
                <code key={i} className="goal-chip">{fmtGoal(g)}</code>
              ))}
            </div>
            <div className="row gap wrap mt-auto">
              <button
                type="button"
                className="btn primary small"
                onClick={async () => {
                  const r = await api.startChallenge(c.id, pid!);
                  nav(`/p/${pid}/studio/${r.architecture_id}`);
                }}
              >
                <IconPlay size={12} /> Start
              </button>
              <button
                type="button"
                className="btn small"
                onClick={() => {
                  setEvalFor(c);
                  setRes(null);
                  setBoard(null);
                  setSelectedRun(completedSims[0]?.id ?? "");
                }}
              >
                Submit run
              </button>
              <button
                type="button"
                className="btn small ghost"
                onClick={async () => {
                  setEvalFor(c);
                  setRes(null);
                  setBoard(await api.leaderboard(c.id));
                }}
              >
                Leaderboard
              </button>
            </div>
          </Card>
        ))}
      </div>

      {evalFor && (
        <Modal title={evalFor.title} onClose={() => { setEvalFor(null); setBoard(null); }}>
          {board ? (
            <TableWrap>
              <table className="table">
                <thead>
                  <tr><th>#</th><th>Engineer</th><th className="r">Score</th></tr>
                </thead>
                <tbody>
                  {board.length ? (
                    board.map((b, i) => (
                      <tr key={i} className={b.you ? "selected" : ""}>
                        <td>{i + 1}</td>
                        <td><strong>{b.user}</strong></td>
                        <td className="r">{b.score}</td>
                      </tr>
                    ))
                  ) : (
                    <tr><td colSpan={3} className="muted">No passing submissions yet.</td></tr>
                  )}
                </tbody>
              </table>
            </TableWrap>
          ) : (
            <div className="col gap-md">
              <p className="muted small">{evalFor.description}</p>
              <label className="field-stack">
                <span>Simulation run</span>
                <select value={selectedRun} onChange={(e) => setSelectedRun(e.target.value)}>
                  {!completedSims.length && <option value="">No completed runs yet</option>}
                  {completedSims.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name || s.id.slice(0, 8)} · {s.architecture_name} v{s.version_number}
                    </option>
                  ))}
                </select>
              </label>
              <div>
                <button
                  type="button"
                  className="btn primary"
                  disabled={!selectedRun}
                  onClick={async () => setRes(await api.evaluateChallenge(evalFor.id, selectedRun))}
                >
                  Evaluate run
                </button>
              </div>
              {res && (
                <div className="col gap-sm mt-xs">
                  <div className="row gap">
                    <Badge dot tone={res.passed ? "good" : "bad"}>
                      {res.passed ? "All criteria passed" : "Criteria not met"}
                    </Badge>
                    {res.passed && <Badge tone="info">Score {res.score}</Badge>}
                  </div>
                  {!res.workload_matches && (
                    <div className="issue error">
                      This run did not use the challenge workload. Run the architecture created by Start without modifying its workload.
                    </div>
                  )}
                  {!res.failures_match && (
                    <div className="issue error">This run did not include the challenge's scheduled failure injection.</div>
                  )}
                  <TableWrap>
                    <table className="table">
                      <tbody>
                        {res.checks.map((c: any, i: number) => (
                          <tr key={i}>
                            <td style={{ width: 28 }}>
                              {c.passed ? <IconCheck size={14} className="good" /> : <IconX size={14} className="bad" />}
                            </td>
                            <td>{fmtGoal(c)}</td>
                            <td className={`r ${c.passed ? "good fw600" : "bad fw600"}`}>
                              {c.metric.includes("cost") ? usd(c.actual) : c.actual?.toFixed?.(4) ?? "–"}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </TableWrap>
                </div>
              )}
            </div>
          )}
        </Modal>
      )}
    </div>
  );
}
