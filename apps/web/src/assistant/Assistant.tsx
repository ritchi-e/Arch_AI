import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { IconPlay, IconPlus, IconSend } from "../components/Icons";
import { Badge, Card, Markdown, Spinner, ago } from "../components/ui";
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

  useEffect(() => {
    if (!simId && sims?.length) setSimId(sims.find((s) => s.status === "completed")?.id ?? "");
  }, [sims]);
  useEffect(() => {
    if (!archId && archs?.length) setArchId(archs[0].id);
  }, [archs]);
  useEffect(() => {
    end.current?.scrollIntoView({ behavior: "smooth" });
  }, [msgs.length, busy]);

  const open = async (id: string) => {
    const c = await api.conversation(id);
    setCid(id);
    setMsgs(c.messages);
    setExperiments([]);
  };

  const send = async (content: string) => {
    if (!content.trim() || busy) return;
    setBusy(true);
    setMsgs((m) => [...m, { role: "user", content }]);
    setText("");
    try {
      let id = cid;
      if (!id) {
        const c = await api.createConversation({
          project_id: pid,
          architecture_id: archId || null,
          simulation_id: simId || null,
        });
        id = c.id;
        setCid(id);
        qc.invalidateQueries({ queryKey: ["convs", pid] });
      }
      const out = await api.sendMessage(id!, { content, simulation_id: simId || null, architecture_id: archId || null });
      setMsgs((m) => [...m, { ...out.message, engine: out.engine }]);
      if (out.experiments?.length) setExperiments(out.experiments);
    } catch (e: any) {
      setMsgs((m) => [...m, { role: "assistant", content: `**Error:** ${e.message}` }]);
    } finally {
      setBusy(false);
    }
  };

  const runExp = async (e: any) => {
    const run = await api.runExperiment({
      architecture_id: e.architecture_id,
      version_id: e.version_id,
      name: e.name,
      config: e.config,
      patch: e.patch,
    });
    nav(`/p/${pid}/runs/${run.id}`);
  };

  return (
    <div className="assistant-page">
      <aside className="conv-pane">
        <div className="conv-pane-h">
          <button
            type="button"
            className="btn primary wide"
            onClick={() => { setCid(null); setMsgs([]); setExperiments([]); }}
          >
            <IconPlus size={14} /> New thread
          </button>
        </div>
        <div className="conv-list">
          {!convs?.length && <div className="muted small" style={{ padding: "8px 10px" }}>No previous threads.</div>}
          {convs?.map((c) => (
            <button key={c.id} type="button" className={`conv ${c.id === cid ? "on" : ""}`} onClick={() => open(c.id)}>
              <div className="truncate fw500">{c.preview || "Conversation"}</div>
              <div className="muted small">{ago(c.created_at)}</div>
            </button>
          ))}
        </div>
      </aside>

      <div className="chat">
        <header className="chat-h">
          <div className="row gap wrap">
            <h2>Engineering Advisor</h2>
            <Badge dot tone={health?.assistant === "llm" ? "good" : ""}>
              {health?.assistant === "llm" ? "Tool-enabled" : "Built-in analyst"}
            </Badge>
          </div>
          <div className="row gap wrap">
            <label className="field inline">
              <span>Design</span>
              <select value={archId} onChange={(e) => setArchId(e.target.value)}>
                {archs?.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
              </select>
            </label>
            <label className="field inline">
              <span>Run</span>
              <select value={simId} onChange={(e) => setSimId(e.target.value)}>
                <option value="">Latest</option>
                {sims?.filter((s) => s.status === "completed").map((s) => (
                  <option key={s.id} value={s.id}>{s.name || s.id.slice(0, 8)}</option>
                ))}
              </select>
            </label>
          </div>
        </header>

        <div className="chat-body">
          {!msgs.length && (
            <div className="chat-empty">
              <h3>Inspect bottlenecks, failures, sizing, and cost</h3>
              <p className="muted">
                Responses cite telemetry from your runs and distinguish <strong>observed facts</strong>,{" "}
                <strong>estimates</strong>, <strong>hypotheses</strong>, and <strong>suggested changes</strong>.
              </p>
              <div className="quick">
                {QUICK.map((q) => (
                  <button key={q} type="button" className="quick-chip" onClick={() => send(q)}>
                    {q}
                  </button>
                ))}
              </div>
            </div>
          )}

          {msgs.map((m, i) => (
            <div key={i} className={`msg ${m.role}`}>
              {m.role === "assistant" ? <Markdown>{m.content}</Markdown> : <div>{m.content}</div>}
              {!!m.tool_calls?.length && (
                <div className="tools">
                  {m.tool_calls.map((t: any, k: number) => (
                    <code key={k} className={t.ok ? "" : "bad"}>{t.name}</code>
                  ))}
                </div>
              )}
            </div>
          ))}

          {busy && (
            <div className="msg assistant">
              <div className="row gap"><Spinner /><span className="muted">Analysing telemetry…</span></div>
            </div>
          )}

          {!!experiments.length && (
            <Card title="Drafted experiments" subtitle="Nothing runs until you explicitly launch an experiment.">
              {experiments.map((e, i) => (
                <div key={i} className="row gap between exp wrap">
                  <div style={{ minWidth: 0 }}>
                    <div className="row gap-xs wrap">
                      <strong>{e.name}</strong> <Badge>{e.kind}</Badge>
                    </div>
                    <div className="muted small">{e.description}</div>
                  </div>
                  <button type="button" className="btn small primary" onClick={() => runExp(e)}>
                    <IconPlay size={12} /> Run
                  </button>
                </div>
              ))}
            </Card>
          )}
          <div ref={end} />
        </div>

        <form className="chat-in" onSubmit={(e) => { e.preventDefault(); send(text); }}>
          <textarea
            value={text}
            rows={2}
            placeholder="Ask about bottlenecks, tail latency, GPU sizing, or cost…"
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                send(text);
              }
            }}
          />
          <button type="submit" className="btn primary" disabled={busy || !text.trim()}>
            <IconSend size={14} /> Send
          </button>
        </form>
      </div>
    </div>
  );
}
