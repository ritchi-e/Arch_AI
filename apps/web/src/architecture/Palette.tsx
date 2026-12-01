import { useMemo, useState } from "react";
import { useCatalog } from "../hooks/queries";
import { CATEGORY_COLORS } from "./graph";
import { Glyph } from "./glyphs";

export default function Palette({ onAdd }: { onAdd: (type: string) => void }) {
  const { data } = useCatalog();
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<Record<string, boolean>>({ traditional: true, ai: true });
  const groups = useMemo(() => {
    const out: Record<string, any[]> = {};
    for (const c of data?.components ?? []) {
      if (q && !`${c.label} ${c.type} ${c.description}`.toLowerCase().includes(q.toLowerCase())) continue;
      (out[c.category] ??= []).push(c);
    }
    return out;
  }, [data, q]);
  return (
    <aside className="palette">
      <input className="search" placeholder="Search components…" value={q} onChange={(e) => setQ(e.target.value)} />
      <div className="palette-scroll">
        {Object.entries(data?.categories ?? {}).map(([cat, title]) => groups[cat]?.length ? (
          <div key={cat} className="pal-group">
            <button className="pal-h" onClick={() => setOpen({ ...open, [cat]: !(open[cat] || q) })}>
              <span className="dot" style={{ background: CATEGORY_COLORS[cat] }} />{title}<span className="muted">{groups[cat].length}</span>
              <span className="chev">{open[cat] || q ? "▾" : "▸"}</span>
            </button>
            {(open[cat] || q) && groups[cat].map((c) => (
              <div key={c.type} className="pal-item" draggable title={c.description}
                onDragStart={(e) => { e.dataTransfer.setData("application/archsim", c.type); e.dataTransfer.effectAllowed = "move"; }}
                onDoubleClick={() => onAdd(c.type)}>
                <span className="pal-icon" style={{ color: CATEGORY_COLORS[cat] }}><Glyph name={c.icon} /></span>
                <span>{c.label}</span>
                {c.is_group && <span className="badge tiny">group</span>}
              </div>
            ))}
          </div>
        ) : null)}
      </div>
      <div className="pal-foot muted small">Drag onto the canvas, or double-click to add. Drop into a region/rack to group.</div>
    </aside>
  );
}
