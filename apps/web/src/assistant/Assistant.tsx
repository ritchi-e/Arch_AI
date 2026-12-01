import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { Badge, Card, Empty, Markdown, Spinner, ago } from "../components/ui";
import { useArchitectures, useSimulations } from "../hooks/queries";
import { api } from "../services/api";

const QUICK = [
  "Why is my p99 latency high?",
  "Review my architecture for single points of failure",
  "What does this cost and where can I save?",
  "Suggest experiments to stress-test this design",
];

export default function Assistant() {
  const { pid } = useParams();
  const [params] = useSearchParams();
  const nav = useNavigate();
  const qc = useQueryClient();
  const { data: archs } = useArchitectures(pid);
  const { data: sims } = useSimulations(pid);
  const { data: convs } = useQuery({ queryKey: ["convs", pid], queryFn: () => api.conversations(pid!) });
  const { data: health } = useQuery({ queryKey: ["health"], queryFn: api.health });
  const [cid, setCid] = useState<string | null>(null);
  const [msgs, setMsgs] = useState<any[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [simId, setSimId] = useState<string>(params.get("sim") ?? "");
  const [archId, setArchId] = useState<string>("");
  const [experiments, setExperiments] = useState<any[]>([]);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => { if (!simId && sims?.length) setSimId(sims.find((s) => s.status === "completed")?.id ?? ""); }, [sims]);
  useEffect(() => { if (!archId && archs?.length) setArchId(archs[0].id); }, [archs]);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth" }); }, [msgs.length, busy]);

  const open = async (id: string) => { const c = await api.conversation(id); setCid(id); setMsgs(c.messages); setExperiments([]); };
  const send = async (content: string) => {
    if (!content.trim() || busy) return;
    setBusy(true);
    setMsgs((m) => [...m, { role: "user", content }]);
    setText("");
    try {
      let id = cid;
      if (!id) {
        const c = await api.createConversation({ project_id: pid, architecture_id: archId || null, simulation_id: simId || null });
        id = c.id; setCid(id); qc.invalidateQueries({ queryKey: ["convs", pid] });
      }
      const out = await api.sendMessage(id!, { content, simulation_id: simId || null, architecture_id: archId || null });
      setMsgs((m) => [...m, { ...out.message, engine: out.engine }]);
      if (out.experiments?.length) setExperiments(out.experiments);
    } catch (e: any) {
      setMsgs((m) => [...m, { role: "assistant", content: `**Error:** ${e.message}` }]);
    } finally { setBusy(false); }
  };
  const runExp = async (e: any) => {
    const run = await api.runExperiment({ architecture_id: e.architecture_id, version_id: e.version_id, name: e.name, config: e.config, patch: e.patch });
    nav(`/p/${pid}/runs/${run.id}`);
  };
  return (
    <div className="page assistant-page">
      <aside className="conv-list">
        <button className="btn primary" onClick={() => { setCid(null); setMsgs([]); setExperiments([]); }}>+ New conversation</button>
        {convs?.map((c) => <button key={c.id} className={`conv ${c.id === cid ? "on" : ""}`} onClick={() => open(c.id)}>
          <div>{c.preview || "Conversation"}</div><div className="muted small">{ago(c.created_at)}</div></button>)}
      </aside>
      <div className="chat">
        <div className="chat-h">
          <h2>AI Engineering Assistant</h2>
          <Badge tone={health?.assistant === "llm" ? "good" : ""}>{health?.assistant === "llm" ? "Claude (tool-enabled)" : "built-in analyst (offline)"}</Badge>
          <div className="spacer" />
          <label className="field inline"><span>architecture</span><select value={archId} onChange={(e) => setArchId(e.target.value)}>{archs?.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</select></label>
          <label className="field inline"><span>run</span><select value={simId} onChange={(e) => setSimId(e.target.value)}><option value="">latest</option>
            {sims?.filter((s) => s.status === "completed").map((s) => <option key={s.id} value={s.id}>{s.name || s.id.slice(0, 8)}</option>)}</select></label>
        </div>
        <div className="chat-body">
          {!msgs.length && (
            <Empty>
              <p>Ask about bottlenecks, failures, scaling, GPU capacity or costs. Answers cite metrics from your runs and label
                <b> observed facts</b>, <b>estimates</b>, <b>hypotheses</b> and <b>suggested changes</b>.</p>
              <div className="quick">{QUICK.map((q) => <button key={q} className="btn" onClick={() => send(q)}>{q}</button>)}</div>
            </Empty>
          )}
          {msgs.map((m, i) => (
            <div key={i} className={`msg ${m.role}`}>
              {m.role === "assistant" ? <Markdown>{m.content}</Markdown> : <div>{m.content}</div>}
              {!!m.tool_calls?.length && <div className="tools">{m.tool_calls.map((t: any, k: number) => <code key={k} className={t.ok ? "" : "bad"}>{t.name}</code>)}</div>}
            </div>
          ))}
          {busy && <div className="msg assistant"><Spinner /> analysing…</div>}
          {!!experiments.length && (
            <Card title="Drafted experiments" actions={<span className="muted small">Nothing runs until you click Run</span>}>
              {experiments.map((e, i) => (
                <div key={i} className="row gap between exp">
                  <div><b>{e.name}</b> <Badge>{e.kind}</Badge><div className="muted small">{e.description}</div></div>
                  <button className="btn tiny primary" onClick={() => runExp(e)}>Run</button>
                </div>
              ))}
            </Card>
          )}
          <div ref={end} />
        </div>
        <form className="chat-in" onSubmit={(e) => { e.preventDefault(); send(text); }}>
          <textarea value={text} rows={2} placeholder="e.g. Why does the database saturate at 1,200 req/s?" onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(text); } }} />
          <button className="btn primary" disabled={busy || !text.trim()}>Send</button>
        </form>
      </div>
    </div>
  );
}
