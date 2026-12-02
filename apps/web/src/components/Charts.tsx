import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, Legend, Line, LineChart,
  ReferenceArea, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";

export const PALETTE = [
  "#0071e3", "#16794b", "#c26a00", "#6e56cf", "#0e8a9c",
  "#d70015", "#4d7c0f", "#be3455", "#475569", "#0284c7",
];

const axis = { stroke: "#86868b", tickLine: false, axisLine: { stroke: "#e5e5ea" }, fontSize: 11 };
const tip = {
  contentStyle: {
    background: "rgba(255, 255, 255, 0.96)",
    border: "1px solid rgba(0, 0, 0, 0.08)",
    borderRadius: 10,
    fontSize: 12,
    color: "#1d1d1f",
    boxShadow: "0 8px 24px rgba(0, 0, 0, 0.10)",
    padding: "8px 11px",
  },
  labelStyle: { color: "#6e6e73", fontWeight: 500, marginBottom: 4 },
};

export function fmt(v: number, digits = 1): string {
  if (v == null || Number.isNaN(v)) return "–";
  const a = Math.abs(v);
  if (a >= 1e6) return (v / 1e6).toFixed(digits) + "M";
  if (a >= 1e4) return (v / 1e3).toFixed(digits) + "k";
  if (a >= 100) return v.toFixed(0);
  return v.toFixed(digits);
}

const tick = (v: number) => (Math.abs(v) < 10 ? String(+v.toFixed(2)) : fmt(v, 0));

export function TimeChart({
  t, series, height = 210, unit = "", onClickSeries, highlight, failures, stacked,
}: {
  t: number[];
  series: { key: string; values: number[]; color?: string; name?: string }[];
  height?: number;
  unit?: string;
  onClickSeries?: (key: string) => void;
  highlight?: string | null;
  failures?: { from: number; to: number }[];
  stacked?: boolean;
}) {
  if (!t.length) {
    return (
      <div className="chart-empty" style={{ height }}>
        <span>Waiting for telemetry data</span>
      </div>
    );
  }
  const data = t.map((x, i) => {
    const row: any = { t: +x.toFixed(2) };
    for (const s of series) row[s.key] = s.values[i];
    return row;
  });
  const C = stacked ? AreaChart : LineChart;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <C data={data} margin={{ top: 8, right: 12, left: 2, bottom: 2 }}>
        <CartesianGrid stroke="#ececf0" strokeDasharray="3 3" vertical={false} />
        <XAxis dataKey="t" {...axis} tickFormatter={(v) => `${v}s`} minTickGap={34} />
        <YAxis {...axis} tickFormatter={(v) => tick(v) + unit} width={54} />
        <Tooltip {...tip} formatter={(v: any) => fmt(+v, 2) + unit} labelFormatter={(l) => `t = ${l}s`} />
        {series.length > 1 && (
          <Legend
            wrapperStyle={{ fontSize: 11, paddingTop: 6, cursor: onClickSeries ? "pointer" : undefined }}
            iconType="plainline"
            onClick={(e: any) => onClickSeries?.(e.dataKey)}
          />
        )}
        {(failures ?? []).map((f, i) => (
          <ReferenceArea key={i} x1={+f.from.toFixed(2)} x2={+f.to.toFixed(2)} fill="#d70015" fillOpacity={0.07} />
        ))}
        {series.map((s, i) =>
          stacked ? (
            <Area
              key={s.key}
              dataKey={s.key}
              name={s.name ?? s.key}
              stroke={s.color ?? PALETTE[i % PALETTE.length]}
              strokeWidth={1.75}
              fill={s.color ?? PALETTE[i % PALETTE.length]}
              fillOpacity={0.14}
              isAnimationActive={false}
              dot={false}
              stackId="1"
            />
          ) : (
            <Line
              key={s.key}
              dataKey={s.key}
              name={s.name ?? s.key}
              stroke={s.color ?? PALETTE[i % PALETTE.length]}
              strokeWidth={highlight === s.key ? 2.8 : 1.75}
              strokeOpacity={highlight && highlight !== s.key ? 0.22 : 1}
              dot={false}
              isAnimationActive={false}
              onClick={() => onClickSeries?.(s.key)}
              style={{ cursor: onClickSeries ? "pointer" : undefined }}
            />
          ),
        )}
      </C>
    </ResponsiveContainer>
  );
}

export function Bars({
  data, x, y, height = 220, unit = "", color = PALETTE[0], onClick,
}: {
  data: any[];
  x: string;
  y: string;
  height?: number;
  unit?: string;
  color?: string;
  onClick?: (row: any) => void;
}) {
  if (!data.length) {
    return (
      <div className="chart-empty" style={{ height }}>
        <span>No data to display</span>
      </div>
    );
  }
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} margin={{ top: 8, right: 12, left: 2, bottom: 2 }}>
        <CartesianGrid stroke="#ececf0" strokeDasharray="3 3" vertical={false} />
        <XAxis
          dataKey={x}
          {...axis}
          interval={0}
          angle={data.length > 5 ? -24 : 0}
          textAnchor={data.length > 5 ? "end" : "middle"}
          height={data.length > 5 ? 62 : 30}
        />
        <YAxis {...axis} tickFormatter={(v) => tick(v) + unit} width={54} />
        <Tooltip {...tip} formatter={(v: any) => fmt(+v, 3) + unit} cursor={{ fill: "rgba(0, 113, 227, 0.05)" }} />
        <Bar
          dataKey={y}
          fill={color}
          radius={[6, 6, 0, 0]}
          maxBarSize={44}
          onClick={(d: any) => onClick?.(d)}
          style={{ cursor: onClick ? "pointer" : undefined }}
          isAnimationActive={false}
        />
      </BarChart>
    </ResponsiveContainer>
  );
}

export function XYChart({
  data, x, lines, height = 230, xLabel,
}: {
  data: any[];
  x: string;
  lines: { key: string; name: string; color?: string; axis?: "left" | "right" }[];
  height?: number;
  xLabel?: string;
}) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={data} margin={{ top: 8, right: 12, left: 2, bottom: xLabel ? 14 : 2 }}>
        <CartesianGrid stroke="#ececf0" strokeDasharray="3 3" vertical={false} />
        <XAxis
          dataKey={x}
          {...axis}
          label={xLabel ? { value: xLabel, position: "insideBottom", offset: -8, fill: "#6e6e73", fontSize: 11 } : undefined}
        />
        <YAxis yAxisId="left" {...axis} tickFormatter={(v) => fmt(v, 0)} width={54} />
        <YAxis yAxisId="right" orientation="right" {...axis} tickFormatter={(v) => fmt(v, 0)} width={54} />
        <Tooltip {...tip} formatter={(v: any) => fmt(+v, 2)} />
        <Legend wrapperStyle={{ fontSize: 11, paddingTop: 6 }} iconType="plainline" />
        {lines.map((l, i) => (
          <Line
            key={l.key}
            yAxisId={l.axis ?? "left"}
            dataKey={l.key}
            name={l.name}
            stroke={l.color ?? PALETTE[i]}
            strokeWidth={2}
            dot={{ r: 3, strokeWidth: 1.5, fill: "#ffffff" }}
            isAnimationActive={false}
          />
        ))}
      </LineChart>
    </ResponsiveContainer>
  );
}
