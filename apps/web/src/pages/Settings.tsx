import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { Card, Spinner } from "../components/ui";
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
    if (p) { setForm({ name: p.name, description: p.description, visibility: p.visibility }); setOverrides(JSON.stringify(p.settings?.catalog_overrides ?? {}, null, 2)); }
  }, [p?.id]);
  if (!p || !form) return <div className="page"><Spinner /></div>;
  const save = async () => {
    setErr(null);
    try {
      const catalog_overrides = JSON.parse(overrides || "{}");
      await api.patchProject(pid!, { ...form, settings: { catalog_overrides } });
      qc.invalidateQueries({ queryKey: ["project", pid] }); setSaved(true); setTimeout(() => setSaved(false), 2000);
    } catch (e: any) { setErr(e.message); }
  };
  return (
    <div className="page">
      <h2>Project settings</h2>
      <div className="grid2">
        <Card title="Project">
          <label className="field"><span>name</span><input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
          <label className="field"><span>description</span><textarea value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></label>
          <label className="field"><span>visibility</span><select value={form.visibility} onChange={(e) => setForm({ ...form, visibility: e.target.value })}><option>private</option><option>public</option></select></label>
        </Card>
        <Card title="Pricing & hardware overrides">
          <p className="muted small">Deep-merged over the catalogue for this project's simulations and estimates. Keys: <code>gpus</code>, <code>instances</code>,
            <code>regions</code>, <code>managed</code>, <code>hosted</code>, <code>self_hosted</code>. Example: <code>{`{"gpus": {"H100-SXM": {"rental_per_hour": 2.1}}}`}</code></p>
          <textarea className="code" rows={10} value={overrides} onChange={(e) => setOverrides(e.target.value)} />
        </Card>
        <Card title="Members">
          <table className="table"><tbody>{members?.map((m) => <tr key={m.user_id}><td>{m.name}</td><td className="muted">{m.email}</td><td>{m.role}</td></tr>)}</tbody></table>
          {p.role === "owner" && (
            <div className="row gap mt">
              <input placeholder="email of a registered user" value={invite.email} onChange={(e) => setInvite({ ...invite, email: e.target.value })} />
              <select value={invite.role} onChange={(e) => setInvite({ ...invite, role: e.target.value })}><option>viewer</option><option>editor</option></select>
              <button className="btn" onClick={async () => { try { await api.addMember(pid!, invite.email, invite.role); qc.invalidateQueries({ queryKey: ["members", pid] }); } catch (e: any) { setErr(e.message); } }}>Add</button>
            </div>
          )}
        </Card>
        <Card title="Danger zone">
          <button className="btn danger" disabled={p.role !== "owner"} onClick={async () => {
            if (confirm(`Delete project "${p.name}" with all architectures and runs? This cannot be undone.`)) { await api.deleteProject(pid!); nav("/"); }
          }}>Delete project</button>
        </Card>
      </div>
      {err && <div className="bad">{err}</div>}
      <button className="btn primary mt" onClick={save}>{saved ? "Saved ✓" : "Save settings"}</button>
    </div>
  );
}
