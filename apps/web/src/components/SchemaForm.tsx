import { useState } from "react";

type Schema = any;

function resolve(s: Schema, root: Schema): Schema {
  if (s?.$ref) {
    const name = s.$ref.split("/").pop();
    return { ...root.$defs?.[name], ...s, $ref: undefined };
  }
  return s;
}

function unwrapNullable(s: Schema, root: Schema): { inner: Schema; nullable: boolean } {
  if (s?.anyOf) {
    const nonNull = s.anyOf.filter((x: Schema) => x.type !== "null");
    const nullable = nonNull.length !== s.anyOf.length;
    if (nonNull.length === 1) {
      return {
        inner: { ...resolve(nonNull[0], root), description: s.description, title: s.title ?? nonNull[0].title },
        nullable,
      };
    }
  }
  return { inner: resolve(s, root), nullable: false };
}

const ACRONYMS: Record<string, string> = {
  rps: "RPS", gpu: "GPU", gpus: "GPUs", cpu: "CPU", kv: "KV", llm: "LLM", pue: "PUE",
  mttr: "MTTR", mtbf: "MTBF", api: "API", ttl: "TTL", slas: "SLAs", sla: "SLA",
  http: "HTTP", rpc: "RPC", mbps: "Mbps", gb: "GB", kb: "KB", kw: "kW", kwh: "kWh",
  cop: "COP", db: "DB", id: "ID", url: "URL", ai: "AI", io: "I/O",
};

export function formatLabel(k: string): string {
  const words = k
    .replace(/_ms$/, " (ms)")
    .replace(/_s$/, " (s)")
    .replace(/_kb$/, " (KB)")
    .replace(/_gb$/, " (GB)")
    .replace(/_kw$/, " (kW)")
    .replace(/_mbps$/, " (Mbps)")
    .replace(/_/g, " ")
    .split(" ");
  return words
    .map((w, i) => {
      const lower = w.toLowerCase();
      if (ACRONYMS[lower]) return ACRONYMS[lower];
      if (i === 0 && !w.startsWith("(")) return w.charAt(0).toUpperCase() + w.slice(1);
      return w;
    })
    .join(" ");
}

export function DistField({ value, onChange }: { value: any; onChange: (v: any) => void }) {
  const v = value ?? { type: "constant", mean: 0 };
  const set = (patch: any) => onChange({ ...v, ...patch });
  return (
    <div className="dist">
      <select value={v.type} onChange={(e) => set({ type: e.target.value })} aria-label="Distribution type">
        {["constant", "normal", "lognormal", "exponential", "uniform", "empirical"].map((t) => (
          <option key={t} value={t}>{t}</option>
        ))}
      </select>
      {v.type === "uniform" ? (
        <>
          <input type="number" title="Minimum" placeholder="min" value={v.min ?? 0} onChange={(e) => set({ min: +e.target.value })} />
          <input type="number" title="Maximum" placeholder="max" value={v.max ?? 0} onChange={(e) => set({ max: +e.target.value })} />
        </>
      ) : v.type === "empirical" ? (
        <span className="muted small">{v.samples?.length ?? 0} measured samples</span>
      ) : (
        <>
          <input type="number" title="Mean" placeholder="mean" value={v.mean ?? 0} step="any" onChange={(e) => set({ mean: +e.target.value })} />
          {(v.type === "normal" || v.type === "lognormal") && (
            <input type="number" title="Coefficient of variation" placeholder="cv" step="0.05" value={v.cv ?? 0} onChange={(e) => set({ cv: +e.target.value })} />
          )}
        </>
      )}
    </div>
  );
}

function JsonField({ value, onChange }: { value: any; onChange: (v: any) => void }) {
  const [text, setText] = useState(JSON.stringify(value ?? null));
  const [err, setErr] = useState(false);
  return (
    <input
      className={`mono ${err ? "invalid" : ""}`}
      value={text}
      onChange={(e) => {
        setText(e.target.value);
        try {
          onChange(JSON.parse(e.target.value));
          setErr(false);
        } catch {
          setErr(true);
        }
      }}
    />
  );
}

export function Field({
  name, schema, root, value, fallback, onChange,
}: {
  name: string; schema: Schema; root: Schema; value: any; fallback: any; onChange: (v: any) => void;
}) {
  const { inner, nullable } = unwrapNullable(schema, root);
  const eff = value !== undefined ? value : fallback;
  const title = inner.description ?? schema.description ?? "";
  let control: JSX.Element;
  const isBool = inner.type === "boolean";

  if (inner.title === "Distribution") {
    control = nullable && eff == null
      ? <button type="button" className="btn tiny" onClick={() => onChange({ type: "lognormal", mean: 10, cv: 0.5 })}>Configure</button>
      : <DistField value={eff} onChange={onChange} />;
  } else if (inner.enum) {
    control = (
      <select value={eff ?? ""} onChange={(e) => onChange(e.target.value)}>
        {inner.enum.map((o: string) => <option key={o} value={o}>{o}</option>)}
      </select>
    );
  } else if (isBool) {
    control = <input type="checkbox" checked={!!eff} onChange={(e) => onChange(e.target.checked)} />;
  } else if (inner.type === "integer" || inner.type === "number") {
    control = (
      <input
        type="number"
        step={inner.type === "integer" ? 1 : "any"}
        value={eff ?? ""}
        placeholder={nullable ? "Auto" : ""}
        min={inner.minimum ?? inner.exclusiveMinimum}
        max={inner.maximum}
        onChange={(e) =>
          onChange(
            e.target.value === ""
              ? (nullable ? null : undefined)
              : inner.type === "integer"
                ? parseInt(e.target.value)
                : parseFloat(e.target.value),
          )
        }
      />
    );
  } else if (inner.type === "object" && inner.properties) {
    return (
      <fieldset className="subform">
        <legend title={title}>{formatLabel(name)}</legend>
        <SchemaForm schema={inner} root={root} value={value ?? {}} defaults={fallback ?? {}} onChange={onChange} />
      </fieldset>
    );
  } else if (inner.type === "string") {
    control = (
      <input
        value={eff ?? ""}
        placeholder={nullable ? "Unset" : ""}
        onChange={(e) => onChange(e.target.value === "" && nullable ? null : e.target.value)}
      />
    );
  } else {
    control = <JsonField value={eff} onChange={onChange} />;
  }

  return (
    <label className={`field ${isBool ? "field-bool" : ""}`} title={title}>
      <span>
        {formatLabel(name)}
        {value !== undefined && <i className="modified" title="Modified from default">•</i>}
      </span>
      {control}
    </label>
  );
}

export default function SchemaForm({
  schema, root, value, defaults, onChange,
}: {
  schema: Schema; root?: Schema; value: Record<string, any>; defaults: Record<string, any>; onChange: (v: Record<string, any>) => void;
}) {
  const r = root ?? schema;
  const props = schema.properties ?? {};
  return (
    <div className="schema-form">
      {Object.entries(props).map(([k, s]) => (
        <Field
          key={k}
          name={k}
          schema={s}
          root={r}
          value={value?.[k]}
          fallback={defaults?.[k]}
          onChange={(v) => {
            const next = { ...(value ?? {}) };
            if (v === undefined) delete next[k];
            else next[k] = v;
            onChange(next);
          }}
        />
      ))}
    </div>
  );
}
