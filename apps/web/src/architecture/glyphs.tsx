// Minimal stroke icon set (24x24, currentColor) keyed by the catalogue's icon names.
const P: Record<string, string> = {
  users: "M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75",
  server: "M2 4h20v6H2zM2 14h20v6H2zM6 7h.01M6 17h.01",
  split: "M16 3h5v5M8 3H3v5M21 3l-7.5 7.5M3 3l7.5 7.5M12 12v9",
  database: "M12 2c5 0 9 1.3 9 3s-4 3-9 3-9-1.3-9-3 4-3 9-3zM3 5v14c0 1.7 4 3 9 3s9-1.3 9-3V5M3 12c0 1.7 4 3 9 3s9-1.3 9-3",
  zap: "M13 2 3 14h9l-1 8 10-12h-9z",
  list: "M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01",
  globe: "M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zM2 12h20M12 2a15 15 0 0 1 0 20M12 2a15 15 0 0 0 0 20",
  archive: "M3 3h18v5H3zM5 8v13h14V8M10 12h4",
  cloud: "M17.5 19H9a7 7 0 1 1 6.7-9h1.8a4.5 4.5 0 1 1 0 9z",
  cpu: "M6 6h12v12H6zM9 9h6v6H9zM9 1v3M15 1v3M9 20v3M15 20v3M20 9h3M20 14h3M1 9h3M1 14h3",
  sparkles: "M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9zM19 15l.9 2.1L22 18l-2.1.9L19 21l-.9-2.1L16 18l2.1-.9z",
  binary: "M6 4h2v6H6zM14 14h2v6h-2zM14 4v6M18 4v6M6 14v6M10 14v6",
  boxes: "M3 7l4-2 4 2v5l-4 2-4-2zM13 7l4-2 4 2v5l-4 2-4-2zM8 15l4-2 4 2v5l-4 2-4-2z",
  "git-branch": "M6 3v12M18 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM18 9a9 9 0 0 1-9 9",
  workflow: "M3 3h6v6H3zM15 15h6v6h-6zM6 9v3a3 3 0 0 0 3 3h6",
  bot: "M12 8V4H8M4 8h16v12H4zM2 14h2M20 14h2M9 13v2M15 13v2",
  network: "M9 2h6v6H9zM2 16h6v6H2zM16 16h6v6h-6zM5 16v-4h14v4M12 12V8",
  map: "M1 6v16l7-4 8 4 7-4V2l-7 4-8-4zM8 2v16M16 6v16",
  "square-dashed": "M5 3h2M11 3h2M17 3h2M3 5v2M3 11v2M3 17v2M21 5v2M21 11v2M21 17v2M5 21h2M11 21h2M17 21h2",
  ship: "M2 20c2 1 4 1 6 0s4-1 6 0 4 1 6 0M4 18l-1-5h18l-2 5M12 13V3M7 8h10",
  shield: "M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z",
  "shield-check": "M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10zM9 12l2 2 4-4",
  "hard-drive": "M22 12H2M5.5 5h13L22 12v6a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2v-6zM6 16h.01M10 16h.01",
  router: "M2 14h20v6H2zM6 17h.01M10 17h.01M15 10a4 4 0 0 1 5 0M13 7a8 8 0 0 1 9 0",
  plug: "M12 22v-5M9 8V2M15 8V2M18 8v5a6 6 0 0 1-12 0V8z",
  battery: "M2 7h16v10H2zM22 11v2M6 11v2M10 11v2",
  snowflake: "M12 2v20M2 12h20M4.9 4.9l14.2 14.2M19.1 4.9 4.9 19.1",
  cable: "M4 9a2 2 0 0 1-2-2V5h6v2a2 2 0 0 1-2 2zM3 9v11M17 21v-2a2 2 0 0 1 2-2h2v6M20 17V4a2 2 0 0 0-4 0v13",
  "ethernet-port": "M3 9h18v9H3zM7 18v-3M11 18v-3M15 18v-3M8 9V6h8v3",
  dumbbell: "M6 6v12M18 6v12M2 9v6M22 9v6M6 12h12",
  "at-sign": "M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM16 8v5a3 3 0 0 0 6 0v-1a10 10 0 1 0-4 8",
  "door-open": "M13 4h3a2 2 0 0 1 2 2v14M2 20h20M13 4l-7 2v14h7zM10 12v.01",
  shuffle: "M16 3h5v5M4 20 21 3M21 16v5h-5M15 15l6 6M4 4l5 5",
  package: "M16.5 9.4 7.5 4.2M21 16V8l-9-5-9 5v8l9 5zM3.3 7 12 12l8.7-5M12 22V12",
  layers: "M12 2 2 7l10 5 10-5zM2 17l10 5 10-5M2 12l10 5 10-5",
  search: "M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16zM21 21l-4.3-4.3",
  "folder-tree": "M3 3h6l2 2h4v5H3zM3 14h6l2 2h4v5H3zM3 10v4",
  "list-ordered": "M10 6h11M10 12h11M10 18h11M4 6h1v4M4 10h2M6 18H4c0-1 2-2 2-3s-1-1.5-2-1",
  "clipboard-check": "M9 2h6v4H9zM16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2M9 14l2 2 4-4",
  book: "M4 19.5A2.5 2.5 0 0 1 6.5 17H20V2H6.5A2.5 2.5 0 0 0 4 4.5zM4 19.5A2.5 2.5 0 0 0 6.5 22H20v-5",
  "server-cog": "M2 4h20v6H2zM2 14h9v6H2zM6 7h.01M17 15a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
  "memory-stick": "M3 6h18v10H3zM7 16v3M11 16v3M15 16v3M7 10h2M13 10h2",
  container: "M22 7.7 12 2 2 7.7v8.6L12 22l10-5.7zM2 7.7l10 5.7 10-5.7M12 22V13.4",
  monitor: "M2 3h20v14H2zM8 21h8M12 17v4",
  "users-round": "M18 21a8 8 0 0 0-16 0M10 13a5 5 0 1 0 0-10 5 5 0 0 0 0 10zM22 20c0-3.4-2-6.5-5-8a5 5 0 0 0-.5-9",
  flame: "M8.5 14.5A2.5 2.5 0 0 0 11 12c0-1.4-.5-2-1-3-1.1-2.1-.2-4.1 2-6 .5 2.5 2 4.9 4 6.5 2 1.6 3 3.5 3 5.5a7 7 0 1 1-14 0c0-1.2.4-2.3 1-3.2.3 1.9 1.4 2.7 2.5 2.7z",
  "globe-2": "M21.5 12A9.5 9.5 0 1 1 12 2.5M2.5 12h19M12 2.5c2.5 2.6 4 6 4 9.5s-1.5 6.9-4 9.5",
  box: "M21 16V8l-9-5-9 5v8l9 5zM3.3 7 12 12l8.7-5M12 22V12",
};

export function Glyph({ name, size = 16 }: { name: string; size?: number }) {
  const d = P[name] ?? P.box;
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d={d} />
    </svg>
  );
}
