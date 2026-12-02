import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { IconArrowRight, IconLayers, IconPlus } from "../components/Icons";
import { Badge, Empty, Modal, Spinner, ago } from "../components/ui";
import { api } from "../services/api";

export default function Dashboard() {
  const { data, isLoading } = useQuery({ queryKey: ["projects"], queryFn: api.projects });
  const [tpls, setTpls] = useState<any[]>([]);
  const [modalOpen, setModalOpen] = useState(false);
  const [name, setName] = useState("");
  const [tpl, setTpl] = useState("first_experiment");
  const [creating, setCreating] = useState(false);
  const nav = useNavigate();
  const qc = useQueryClient();

  useEffect(() => {
    api.templates().then(setTpls).catch(() => {});
  }, []);

  const openModal = (templateId = "first_experiment", suggestedName = "") => {
    setTpl(templateId);
    setName(suggestedName);
    setModalOpen(true);
  };

  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    setCreating(true);
    try {
      const selectedTpl = tpls.find((t) => t.id === tpl);
      const projectName = name.trim() || selectedTpl?.name || "Untitled project";
      const p = await api.createProject({ name: projectName, template: tpl || null });
      qc.invalidateQueries({ queryKey: ["projects"] });
      setModalOpen(false);
      nav(p.first_architecture_id ? `/p/${p.id}/studio/${p.first_architecture_id}` : `/p/${p.id}/studio`);
    } finally {
      setCreating(false);
    }
  };

  const selectedTpl = tpls.find((t) => t.id === tpl);

  return (
    <div className="page">
      <header className="page-h">
        <div>
          <h1 className="page-title">Projects</h1>
          <p className="page-sub">
            Model distributed architectures, validate behavior under load, and evaluate capacity and cost.
          </p>
        </div>
        <button type="button" className="btn primary" onClick={() => openModal("first_experiment", "")}>
          <IconPlus size={15} /> New project
        </button>
      </header>

      <section className="section">
        <div className="section-h">
          <h2>Workspace</h2>
          {data && <span className="muted small">{data.length} {data.length === 1 ? "project" : "projects"}</span>}
        </div>

        {isLoading ? (
          <div className="card"><Empty><Spinner /></Empty></div>
        ) : !data?.length ? (
          <div className="card empty-hero">
            <div className="empty-icon"><IconLayers size={22} /></div>
            <h3>No projects yet</h3>
            <p className="muted">Start from a blank canvas or choose a reference architecture below.</p>
            <button type="button" className="btn primary" onClick={() => openModal("first_experiment", "")}>
              <IconPlus size={15} /> Create your first project
            </button>
          </div>
        ) : (
          <div className="grid3">
            {data.map((p) => (
              <Link key={p.id} to={`/p/${p.id}/studio`} className="card link project-card">
                <div className="row between gap">
                  <h3 className="truncate">{p.name}</h3>
                  <Badge>{p.role}</Badge>
                </div>
                {p.description ? (
                  <p className="muted small clamp2">{p.description}</p>
                ) : (
                  <p className="muted small">Architecture workspace</p>
                )}
                <div className="project-card-foot">
                  <span>{p.architectures} {p.architectures === 1 ? "design" : "designs"} · {p.simulations} {p.simulations === 1 ? "run" : "runs"}</span>
                  <span>{ago(p.updated_at)}</span>
                </div>
              </Link>
            ))}
          </div>
        )}
      </section>

      {!!tpls.length && (
        <section className="section">
          <div className="section-h">
            <div>
              <h2>Reference architectures</h2>
              <p className="muted small">Pre-configured topologies ready to simulate and modify.</p>
            </div>
          </div>
          <div className="grid3">
            <button type="button" className="card link new tpl-card" onClick={() => openModal("", "")}>
              <div className="row between gap">
                <h3>Blank canvas</h3>
                <IconPlus size={15} className="muted" />
              </div>
              <p className="muted small">Begin with an empty workspace and assemble components from the catalog.</p>
              <div className="project-card-foot">
                <span>Empty topology</span>
                <span className="accent-link">Create <IconArrowRight size={12} /></span>
              </div>
            </button>

            {tpls.map((t) => (
              <button
                type="button"
                key={t.id}
                className="card link tpl-card"
                onClick={() => openModal(t.id, t.name)}
              >
                <div className="row between gap">
                  <h3 className="truncate">{t.name}</h3>
                </div>
                <p className="muted small clamp2">{t.description}</p>
                <div className="project-card-foot">
                  <span>{t.components} components</span>
                  <span className="accent-link">Use template <IconArrowRight size={12} /></span>
                </div>
              </button>
            ))}
          </div>
        </section>
      )}

      {modalOpen && (
        <Modal title="New project" onClose={() => setModalOpen(false)}>
          <form onSubmit={create} className="col gap-md">
            <label className="field-stack">
              <span>Project name</span>
              <input
                autoFocus
                value={name}
                placeholder={selectedTpl?.name || "e.g. Checkout platform"}
                onChange={(e) => setName(e.target.value)}
              />
            </label>
            <label className="field-stack">
              <span>Starting template</span>
              <select value={tpl} onChange={(e) => setTpl(e.target.value)}>
                <option value="">Blank canvas</option>
                {tpls.map((t) => (
                  <option key={t.id} value={t.id}>{t.name}</option>
                ))}
              </select>
            </label>
            {selectedTpl?.description && (
              <div className="callout">{selectedTpl.description}</div>
            )}
            <div className="row gap end mt-sm">
              <button type="button" className="btn" onClick={() => setModalOpen(false)}>Cancel</button>
              <button className="btn primary" disabled={creating}>
                {creating ? "Creating…" : "Create project"}
              </button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  );
}
