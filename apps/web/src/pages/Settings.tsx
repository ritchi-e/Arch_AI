import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { IconCheck, IconTrash } from "../components/Icons";
import { Badge, Card, Spinner, TableWrap } from "../components/ui";
import { useProject } from "../hooks/queries";
import { api } from "../services/api";

export default function Settings() {
  const { pid } = useParams();
  const { data: p } = useProject(pid);
  const { data: members } = useQuery({ queryKey: ["members", pid], queryFn: () => api.members(pid!) });
  const qc = useQueryClient();
  const nav = useNavigate();
  const [form, setForm] = useState<any>(null);
  const [overrides, setOverrides] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [invite, setInvite] = useState({ email: "", role: "viewer" });

  useEffect(() => {
    if (p) {
      setForm({ name: p.name, description: p.description, visibility: p.visibility });
      setOverrides(JSON.stringify(p.settings?.catalog_overrides ?? {}, null, 2));
    }
  }, [p?.id]);

  if (!p || !form) return <div className="page"><Spinner /></div>;

  const save = async () => {
    setErr(null);
    try {
      const catalog_overrides = JSON.parse(overrides || "{}");
      await api.patchProject(pid!, { ...form, settings: { catalog_overrides } });
      qc.invalidateQueries({ queryKey: ["project", pid] });
      qc.invalidateQueries({ queryKey: ["projects"] });
      setSaved(true);
      setTimeout(() => setSaved(false), 2400);
    } catch (e: any) {
      setErr(e.message);
    }
  };

  return (
    <div className="page page-narrow">
      <header className="page-h">
        <div>
          <h1 className="page-title">Settings</h1>
          <p className="page-sub">Manage project metadata, pricing overrides, and collaborator access.</p>
        </div>
        <button type="button" className="btn primary" onClick={save}>
          {saved ? <><IconCheck size={15} /> Saved</> : "Save changes"}
        </button>
      </header>

      {err && <div className="issue error mb">{err}</div>}

      <div className="col gap-lg">
        <Card title="General" subtitle="Basic project details and visibility.">
          <div className="col gap-sm">
            <label className="field-stack">
              <span>Project name</span>
              <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
            </label>
            <label className="field-stack">
              <span>Description</span>
              <textarea rows={3} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
            </label>
            <label className="field-stack" style={{ maxWidth: 240 }}>
              <span>Visibility</span>
              <select value={form.visibility} onChange={(e) => setForm({ ...form, visibility: e.target.value })}>
                <option value="private">Private</option>
                <option value="public">Public</option>
              </select>
            </label>
          </div>
        </Card>

        <Card
          title="Pricing & hardware overrides"
          subtitle="Deep-merged over the default catalog for simulations and cost estimates."
        >
          <p className="muted small mb-sm">
            Supported keys: <code>gpus</code>, <code>instances</code>, <code>regions</code>, <code>managed</code>,{" "}
            <code>hosted</code>, <code>self_hosted</code>. Example:{" "}
            <code>{`{"gpus": {"H100-SXM": {"rental_per_hour": 2.1}}}`}</code>
          </p>
          <textarea className="code" rows={9} value={overrides} onChange={(e) => setOverrides(e.target.value)} />
        </Card>

        <Card title="Members" subtitle="Collaborators with access to this project.">
          <TableWrap>
            <table className="table">
              <thead>
                <tr><th>Name</th><th>Email</th><th>Role</th></tr>
              </thead>
              <tbody>
                {members?.map((m) => (
                  <tr key={m.user_id}>
                    <td><strong>{m.name}</strong></td>
                    <td className="muted">{m.email}</td>
                    <td><Badge>{m.role}</Badge></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableWrap>

          {p.role === "owner" && (
            <div className="row gap wrap mt">
              <input
                className="grow"
                style={{ minWidth: 200 }}
                placeholder="Email of a registered user"
                value={invite.email}
                onChange={(e) => setInvite({ ...invite, email: e.target.value })}
              />
              <select value={invite.role} onChange={(e) => setInvite({ ...invite, role: e.target.value })}>
                <option value="viewer">Viewer</option>
                <option value="editor">Editor</option>
              </select>
              <button
                type="button"
                className="btn"
                disabled={!invite.email.trim()}
                onClick={async () => {
                  try {
                    await api.addMember(pid!, invite.email, invite.role);
                    setInvite({ email: "", role: "viewer" });
                    qc.invalidateQueries({ queryKey: ["members", pid] });
                  } catch (e: any) {
                    setErr(e.message);
                  }
                }}
              >
                Add member
              </button>
            </div>
          )}
        </Card>

        <Card title="Danger zone" subtitle="Permanent, irreversible actions.">
          <div className="row between gap wrap">
            <div>
              <div className="fw500">Delete this project</div>
              <div className="muted small">Removes all architectures, versions, and simulation runs permanently.</div>
            </div>
            <button
              type="button"
              className="btn danger"
              disabled={p.role !== "owner"}
              onClick={async () => {
                if (confirm(`Delete project "${p.name}" with all architectures and runs? This cannot be undone.`)) {
                  await api.deleteProject(pid!);
                  nav("/");
                }
              }}
            >
              <IconTrash size={14} /> Delete project
            </button>
          </div>
        </Card>
      </div>
    </div>
  );
}
