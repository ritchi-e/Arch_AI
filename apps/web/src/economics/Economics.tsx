import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { Bars } from "../components/Charts";
import SchemaForm from "../components/SchemaForm";
import { Badge, Card, Empty, Spinner, Stat, num, pct, usd } from "../components/ui";
import { useArchitectures, useProject, useSimulations } from "../hooks/queries";
import { api } from "../services/api";
import type { Costs } from "../services/types";

function Breakdown({ c }: { c: Costs }) {
  const ue = c.unit_economics;
  return (
    <>
      <div className="stats">
        <Stat label="Hourly" value={usd(c.hourly_cost)} />
        <Stat label="Monthly" value={usd(c.monthly_cost, 0)} />
        <Stat label="Per 1M requests" value={usd(ue.cost_per_million_successful_requests)} />
        <Stat label="Per 1M generated tokens" value={usd(ue.cost_per_million_generated_tokens)} />
        <Stat label="Per workflow" value={usd(ue.cost_per_completed_workflow, 4)} />
        <Stat label="Electricity" value={`${usd(c.energy.electricity_cost_per_month, 0)}/mo`} sub={`${num(c.energy.facility_kw)} kW facility · ${num(c.energy.kwh_per_month, 0)} kWh/mo`} />
        <Stat label="GPU-hours / month" value={num(c.gpu.gpu_hours_per_month, 0)} />
        <Stat label="Carbon" value={`${num(c.energy.carbon_kg_per_hour, 1)} kg/h`} />
      </div>
      <div className="grid2">
        <Card title="By category ($/h)"><Bars data={Object.entries(c.by_category).map(([k, v]) => ({ k, v }))} x="k" y="v" unit="" /></Card>
        <Card title="Energy by region">
          <table className="table"><thead><tr><th>Region</th><th className="r">IT kW</th><th className="r">PUE</th><th className="r">Facility kW</th><th className="r">$/kWh</th><th className="r">$/h</th></tr></thead>
            <tbody>{Object.entries(c.energy.regions).map(([r, e]: any) => (
              <tr key={r}><td>{r}</td><td className="r">{num(e.it_kw, 2)}</td><td className="r">{e.pue.toFixed(2)}</td><td className="r">{num(e.facility_kw, 2)}</td>
                <td className="r">{e.tariff_per_kwh}</td><td className="r">{e.charged ? usd(e.electricity_cost_per_hour) : <span className="muted">in rental</span>}</td></tr>))}</tbody></table>
          {c.energy.derived_pue_from_equipment && <div className="muted small">PUE implied by modelled cooling/UPS/PDU: {c.energy.derived_pue_from_equipment.toFixed(2)}</div>}
          {ue.failed_workflow_share ? <div className="small warn">{pct(ue.failed_workflow_share)} of workflows failed; their tokens are paid but produce nothing.</div> : null}
        </Card>
        <Card title="Line items" className="span2">
          <table className="table"><thead><tr><th>Item</th><th>Category</th><th className="r">$/hour</th><th className="r">$/month</th><th>Basis</th></tr></thead>
            <tbody>{c.lines.map((l, i) => (
              <tr key={i}><td>{l.name} {l.usage_based && <Badge tone="info">usage</Badge>}</td><td>{l.category}</td>
                <td className="r">{usd(l.hourly, 3)}</td><td className="r">{usd(l.hourly * 730, 0)}</td><td className="muted small">{l.basis}</td></tr>))}</tbody></table>
          <div className="muted small">{c.basis}. Catalogue prices are illustrative reference points; set your own in project settings.</div>
        </Card>
      </div>
    </>
  );
}

export default function Economics() {
  const { pid } = useParams();
  const { data: project } = useProject(pid);
  const { data: archs } = useArchitectures(pid);
  const { data: sims } = useSimulations(pid);
  const { data: defs } = useQuery({ queryKey: ["assump"], queryFn: api.assumptionDefaults });
  const qc = useQueryClient();
  const [source, setSource] = useState<string>("");
  const [assump, setAssump] = useState<any>({});
  const [result, setResult] = useState<Costs | null>(null);
  const [cmp, setCmp] = useState<{ cloud: Costs; self: Costs } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { if (project) setAssump(project.settings?.economics_assumptions ?? {}); }, [project?.id]);
  useEffect(() => {
    if (!source) {
      const s = sims?.find((x) => x.status === "completed");
      if (s) setSource(`sim:${s.id}`); else if (archs?.[0]) setSource(`arch:${archs[0].id}`);
    }
  }, [sims, archs]);
  const body = () => (source.startsWith("sim:") ? { simulation_id: source.slice(4) } : { architecture_id: source.slice(5) });
  const run = async () => {
    setErr(null);
    try {
      setResult(await api.estimate({ ...body(), assumptions: assump }));
      const [cloud, self] = await Promise.all([api.estimate({ ...body(), assumptions: { ...assump, deployment: "cloud" } }), api.estimate({ ...body(), assumptions: { ...assump, deployment: "self_hosted" } })]);
      setCmp({ cloud, self });
    } catch (e: any) { setErr(e.message); }
  };
  useEffect(() => { if (source) run(); }, [source]);
  if (!defs) return <div className="page"><Spinner /></div>;
  return (
    <div className="page">
      <div className="page-h"><h2>Data-centre Economics</h2>
        <select value={source} onChange={(e) => setSource(e.target.value)}>
          <optgroup label="Simulation runs (uses measured utilisation & usage)">
            {sims?.filter((s) => s.status === "completed").map((s) => <option key={s.id} value={`sim:${s.id}`}>{s.name || s.id.slice(0, 8)}</option>)}</optgroup>
          <optgroup label="Architectures (static estimate)">{archs?.map((a) => <option key={a.id} value={`arch:${a.id}`}>{a.name}</option>)}</optgroup>
        </select>
      </div>
      <div className="econ">
        <Card title="Assumptions" actions={<button className="btn tiny" onClick={async () => { await api.patchProject(pid!, { settings: { economics_assumptions: assump } }); qc.invalidateQueries({ queryKey: ["project", pid] }); }}>Save as project default</button>}>
          <SchemaForm schema={defs.schema} value={assump} defaults={defs.defaults} onChange={setAssump} />
          <button className="btn primary mt" onClick={run}>Recalculate</button>
          {err && <div className="bad small">{err}</div>}
        </Card>
        <div>
          {cmp && (
            <Card title="Cloud rental vs self-hosted (same utilisation)">
              <div className="stats">
                <Stat label="Cloud" value={`${usd(cmp.cloud.monthly_cost, 0)}/mo`} sub={`${usd(cmp.cloud.hourly_cost)}/h`} />
                <Stat label="Self-hosted" value={`${usd(cmp.self.monthly_cost, 0)}/mo`} sub={`incl. ${usd(cmp.self.energy.electricity_cost_per_month, 0)}/mo electricity`} />
                <Stat label="Difference" value={pct((cmp.self.monthly_cost - cmp.cloud.monthly_cost) / Math.max(1e-9, cmp.cloud.monthly_cost), 0)} tone={cmp.self.monthly_cost < cmp.cloud.monthly_cost ? "good" : "bad"} sub="self-hosted vs cloud" />
              </div>
            </Card>
          )}
          {result ? <Breakdown c={result} /> : <Empty>Select an architecture or run.</Empty>}
        </div>
      </div>
    </div>
  );
}
