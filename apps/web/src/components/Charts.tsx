import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis, Area, AreaChart, BarChart, Bar, ReferenceArea } from "recharts";

export const PALETTE = ["#818cf8", "#34d399", "#f472b6", "#fbbf24", "#38bdf8", "#f87171", "#a3e635", "#c084fc", "#fb923c", "#2dd4bf"];

const axis = { stroke: "var(--muted)", fontSize: 11 };
const tip = { contentStyle: { background: "var(--panel-2)", border: "1px solid var(--border)", borderRadius: 8, fontSize: 12 }, labelStyle: { color: "var(--muted)" } };

export function fmt(v: number, digits = 1): string {
  if (v == null || Number.isNaN(v)) return "–";
  const a = Math.abs(v);
  if (a >= 1e6) return (v / 1e6).toFixed(digits) + "M";
  if (a >= 1e4) return (v / 1e3).toFixed(digits) + "k";
  if (a >= 100) return v.toFixed(0);
  return v.toFixed(digits);
}

const tick = (v: number) => (Math.abs(v) < 10 ? String(+v.toFixed(2)) : fmt(v, 0));

export function TimeChart({ t, series, height = 200, unit = "", onClickSeries, highlight, failures, stacked }: {
  t: number[]; series: { key: string; values: number[]; color?: string; name?: string }[]; height?: number; unit?: string;
  onClickSeries?: (key: string) => void; highlight?: string | null; failures?: { from: number; to: number }[]; stacked?: boolean;
}) {
  const data = t.map((x, i) => {
    const row: any = { t: +x.toFixed(2) };
    for (const s of series) row[s.key] = s.values[i];
    return row;
  });
  const C = stacked ? AreaChart : LineChart;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <C data={data} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
        <CartesianGrid stroke="var(--grid)" vertical={false} />
        <XAxis dataKey="t" {...axis} tickFormatter={(v) => `${v}s`} minTickGap={30} />
        <YAxis {...axis} tickFormatter={(v) => tick(v) + unit} width={52} />
        <Tooltip {...tip} formatter={(v: any) => fmt(+v, 2) + unit} labelFormatter={(l) => `t = ${l}s`} />
        {series.length > 1 && <Legend wrapperStyle={{ fontSize: 11, cursor: onClickSeries ? "pointer" : undefined }}
          onClick={(e: any) => onClickSeries?.(e.dataKey)} />}
        {(failures ?? []).map((f, i) => <ReferenceArea key={i} x1={+f.from.toFixed(2)} x2={+f.to.toFixed(2)} fill="#f87171" fillOpacity={0.08} />)}
        {series.map((s, i) => stacked ? (
          <Area key={s.key} dataKey={s.key} name={s.name ?? s.key} stroke={s.color ?? PALETTE[i % PALETTE.length]}
            fill={s.color ?? PALETTE[i % PALETTE.length]} fillOpacity={0.2} isAnimationActive={false} dot={false} stackId="1" />
        ) : (
          <Line key={s.key} dataKey={s.key} name={s.name ?? s.key} stroke={s.color ?? PALETTE[i % PALETTE.length]}
            strokeWidth={highlight === s.key ? 3 : 1.6} strokeOpacity={highlight && highlight !== s.key ? 0.25 : 1}
            dot={false} isAnimationActive={false} onClick={() => onClickSeries?.(s.key)} style={{ cursor: onClickSeries ? "pointer" : undefined }} />
        ))}
      </C>
    </ResponsiveContainer>
  );
}

export function Bars({ data, x, y, height = 220, unit = "", color = PALETTE[0], onClick }: {
  data: any[]; x: string; y: string; height?: number; unit?: string; color?: string; onClick?: (row: any) => void;
}) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
        <CartesianGrid stroke="var(--grid)" vertical={false} />
        <XAxis dataKey={x} {...axis} interval={0} angle={data.length > 6 ? -25 : 0} textAnchor={data.length > 6 ? "end" : "middle"} height={data.length > 6 ? 60 : 30} />
        <YAxis {...axis} tickFormatter={(v) => tick(v) + unit} width={52} />
        <Tooltip {...tip} formatter={(v: any) => fmt(+v, 3) + unit} cursor={{ fill: "rgba(255,255,255,0.04)" }} />
        <Bar dataKey={y} fill={color} radius={[4, 4, 0, 0]} onClick={(d: any) => onClick?.(d)} style={{ cursor: onClick ? "pointer" : undefined }} isAnimationActive={false} />
      </BarChart>
    </ResponsiveContainer>
  );
}

export function XYChart({ data, x, lines, height = 220, xLabel }: { data: any[]; x: string; lines: { key: string; name: string; color?: string; axis?: "left" | "right" }[]; height?: number; xLabel?: string }) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={data} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
        <CartesianGrid stroke="var(--grid)" vertical={false} />
        <XAxis dataKey={x} {...axis} label={xLabel ? { value: xLabel, position: "insideBottom", offset: -2, fill: "var(--muted)", fontSize: 11 } : undefined} />
        <YAxis yAxisId="left" {...axis} tickFormatter={(v) => fmt(v, 0)} width={52} />
        <YAxis yAxisId="right" orientation="right" {...axis} tickFormatter={(v) => fmt(v, 0)} width={52} />
        <Tooltip {...tip} formatter={(v: any) => fmt(+v, 2)} />
        <Legend wrapperStyle={{ fontSize: 11 }} />
        {lines.map((l, i) => <Line key={l.key} yAxisId={l.axis ?? "left"} dataKey={l.key} name={l.name} stroke={l.color ?? PALETTE[i]} dot isAnimationActive={false} />)}
      </LineChart>
    </ResponsiveContainer>
  );
}
