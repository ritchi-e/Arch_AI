import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Card, Empty, Spinner, ago } from "../components/ui";
import { api } from "../services/api";

export default function Dashboard() {
  const { data } = useQuery({ queryKey: ["projects"], queryFn: api.projects });
  const [tpls, setTpls] = useState<any[]>([]);
  const [name, setName] = useState("");
  const [tpl, setTpl] = useState("first_experiment");
  const nav = useNavigate();
  const qc = useQueryClient();
  useEffect(() => { api.templates().then(setTpls); }, []);
  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    const p = await api.createProject({ name: name || "New project", template: tpl || null });
    qc.invalidateQueries({ queryKey: ["projects"] });
    nav(p.first_architecture_id ? `/p/${p.id}/studio/${p.first_architecture_id}` : `/p/${p.id}/studio`);
  };
  return (
    <div className="page">
      <div className="hero">
        <h1>Architecture decisions with observable, measurable, explainable consequences.</h1>
        <p className="muted">Design systems from user traffic to GPU clusters, run discrete-event simulations, inject failures, compare versions, price them and ask the assistant why.</p>
      </div>
      <div className="grid2">
        <Card title="New project">
          <form onSubmit={create} className="col gap">
            <label className="field"><span>name</span><input value={name} placeholder="e.g. Checkout platform" onChange={(e) => setName(e.target.value)} /></label>
            <label className="field"><span>start from</span>
              <select value={tpl} onChange={(e) => setTpl(e.target.value)}>
                <option value="">Blank canvas</option>
                {tpls.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
              </select></label>
            <p className="muted small">{tpls.find((t) => t.id === tpl)?.description}</p>
            <button className="btn primary">Create project</button>
          </form>
        </Card>
        <Card title="Your projects">
          {!data ? <Spinner /> : !data.length ? <Empty>No projects yet.</Empty> : (
            <div className="plist">
              {data.map((p) => (
                <Link key={p.id} to={`/p/${p.id}/studio`} className="prow">
                  <div><b>{p.name}</b><div className="muted small">{p.description}</div></div>
                  <div className="muted small r">{p.architectures} architectures · {p.simulations} runs<br />{p.role} · updated {ago(p.updated_at)}</div>
                </Link>
              ))}
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}
