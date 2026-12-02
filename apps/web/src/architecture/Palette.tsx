import { useMemo, useState } from "react";
import { IconChevronDown, IconChevronRight, IconSearch } from "../components/Icons";
import { useCatalog } from "../hooks/queries";
import { CATEGORY_COLORS } from "./graph";
import { Glyph } from "./glyphs";

export default function Palette({ onAdd }: { onAdd: (type: string) => void }) {
  const { data } = useCatalog();
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<Record<string, boolean>>({ traditional: true, ai: true });

  const groups = useMemo(() => {
    const out: Record<string, Record<string, any[]>> = {};
    const needle = q.toLowerCase();
    for (const c of data?.components ?? []) {
      if (q && !`${c.label} ${c.type} ${c.description} ${c.group}`.toLowerCase().includes(needle)) continue;
      ((out[c.category] ??= {})[c.group || "Other"] ??= []).push(c);
    }
    return out;
  }, [data, q]);

  const count = (cat: string) => Object.values(groups[cat] ?? {}).reduce((n, l) => n + l.length, 0);

  return (
    <aside className="palette">
      <div className="search-wrap">
        <IconSearch size={14} className="search-icon" />
        <input
          className="search"
          placeholder="Search library…"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
      </div>
      <div className="palette-scroll">
        {Object.entries(data?.categories ?? {}).map(([cat, title]) =>
          count(cat) ? (
            <div key={cat} className="pal-group">
              <button
                type="button"
                className="pal-h"
                onClick={() => setOpen({ ...open, [cat]: !(open[cat] || q) })}
              >
                <span className="dot" style={{ background: CATEGORY_COLORS[cat] }} />
                <span className="truncate">{title}</span>
                <span className="pal-count">{count(cat)}</span>
                <span className="chev">
                  {open[cat] || q ? <IconChevronDown size={13} /> : <IconChevronRight size={13} />}
                </span>
              </button>
              {(open[cat] || q) &&
                Object.entries(groups[cat]).map(([group, items]) => (
                  <div key={group} className="pal-sub">
                    <div className="pal-sub-h">{group}</div>
                    {items.map((c) => (
                      <div
                        key={c.type}
                        className="pal-item"
                        draggable
                        title={c.description}
                        onDragStart={(e) => {
                          e.dataTransfer.setData("application/archsim", c.type);
                          e.dataTransfer.effectAllowed = "move";
                        }}
                        onDoubleClick={() => onAdd(c.type)}
                      >
                        <span className="pal-icon" style={{ color: CATEGORY_COLORS[cat] }}>
                          <Glyph name={c.icon} size={15} />
                        </span>
                        <span className="truncate">{c.label}</span>
                        {c.is_group && <span className="badge tiny">group</span>}
                        {c.is_source && <span className="badge tiny">source</span>}
                      </div>
                    ))}
                  </div>
                ))}
            </div>
          ) : null,
        )}
      </div>
      <div className="pal-foot muted small">Drag onto canvas or double-click to add.</div>
    </aside>
  );
}
