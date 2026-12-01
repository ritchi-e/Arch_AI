import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { Badge, Card, Modal, Spinner, usd } from "../components/ui";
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
  const [evalFor, setEvalFor] = useState<any | null>(null);
  const [res, setRes] = useState<any | null>(null);
  const [board, setBoard] = useState<any[] | null>(null);
  if (!data) return <div className="page"><Spinner /></div>;
  return (
    <div className="page">
      <h2>Challenges</h2>
      <p className="muted">Each challenge gives you a starting architecture and a fixed workload. Change the design until it meets every goal, then submit a run.
        Score rewards cheaper passing designs.</p>
      <div className="grid3">
        {data.map((c) => (
          <Card key={c.id} title={c.title} actions={<Badge tone={LEVEL_TONE[c.level]}>{c.level}</Badge>}>
            <p className="small">{c.summary}</p>
            <ul className="goals">{c.goals.map((g: any, i: number) => <li key={i}><code>{fmtGoal(g)}</code></li>)}</ul>
            <div className="row gap wrap">
              <button className="btn primary tiny" onClick={async () => { const r = await api.startChallenge(c.id, pid!); nav(`/p/${pid}/studio/${r.architecture_id}`); }}>Start</button>
              <button className="btn tiny" onClick={() => { setEvalFor(c); setRes(null); }}>Submit a run</button>
              <button className="btn tiny ghost" onClick={async () => { setEvalFor(c); setRes(null); setBoard(await api.leaderboard(c.id)); }}>Leaderboard</button>
            </div>
          </Card>
        ))}
      </div>
      {evalFor && (
        <Modal title={evalFor.title} onClose={() => { setEvalFor(null); setBoard(null); }}>
          {board ? (
            <table className="table"><thead><tr><th>#</th><th>Engineer</th><th className="r">Score</th></tr></thead>
              <tbody>{board.length ? board.map((b, i) => <tr key={i} className={b.you ? "selected" : ""}><td>{i + 1}</td><td>{b.user}</td><td className="r">{b.score}</td></tr>)
                : <tr><td colSpan={3} className="muted">No passing submissions yet.</td></tr>}</tbody></table>
          ) : (
            <>
              <p className="muted small">{evalFor.description}</p>
              <label className="field"><span>run</span>
                <select id="evalrun">{sims?.filter((s) => s.status === "completed").map((s) => <option key={s.id} value={s.id}>{s.name || s.id.slice(0, 8)} · {s.architecture_name} v{s.version_number}</option>)}</select></label>
              <button className="btn primary" onClick={async () => setRes(await api.evaluateChallenge(evalFor.id, (document.getElementById("evalrun") as HTMLSelectElement).value))}>Evaluate</button>
              {res && (
                <div className="mt">
                  <h4>{res.passed ? "✅ Passed" : "❌ Not yet"} {res.passed && <Badge tone="good">score {res.score}</Badge>}</h4>
                  {!res.workload_matches && <div className="issue error">The run did not use the challenge workload. Run the architecture created by Start without changing the workload.</div>}
                  {!res.failures_match && <div className="issue error">The run did not include the challenge's failure injection.</div>}
                  <table className="table"><tbody>{res.checks.map((c: any, i: number) => (
                    <tr key={i}><td>{c.passed ? "✓" : "✗"}</td><td>{fmtGoal(c)}</td><td className={`r ${c.passed ? "good" : "bad"}`}>{c.metric.includes("cost") ? usd(c.actual) : c.actual?.toFixed?.(4) ?? "–"}</td></tr>))}</tbody></table>
                </div>
              )}
            </>
          )}
        </Modal>
      )}
    </div>
  );
}
