import { useEffect, useRef, useState, type PointerEvent, type ReactNode, type RefObject } from "react";
import { ChartLine, Maximize2, Pin, PinOff, X } from "lucide-react";
import type { BranchNode } from "../connector/engine";
import { monthName } from "../connector/twin";
import { numberFormat, useT } from "../i18n";
import { useMobileLayout } from "./mobileLayout";
import { useBands } from "./useStateRanges";

interface Props {
  nodes: Record<string, BranchNode>;
  rootId: string;
  activeId: string;
  pinned: string[];
  onTogglePin: (id: string) => void;
  month: number;
}

/** Desktop: interactive card with click-to-pin. Mobile: a preview button that opens a full-screen chart. */
export function PathChart(props: Props) {
  return useMobileLayout() ? <MobilePathChart {...props} /> : <DesktopPathChart {...props} />;
}

// ---------------------------------------------------------------- shared plot

const PAD = { top: 10, right: 10, bottom: 22, left: 48 };

/** Round step (1, 2 or 5 × 10^k) giving about `count` ticks across the span. */
function niceTicks(min: number, max: number, count = 4): number[] {
  const raw = (max - min) / count || 1;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((f) => f * mag).find((s) => s >= raw) ?? raw;
  const ticks: number[] = [];
  for (let v = Math.ceil(min / step) * step; v <= max + 1e-9; v += step) ticks.push(Math.round(v) || 0); // no "-0"
  return ticks;
}

function useWidth(ref: RefObject<HTMLElement | null>, fallback = 320) {
  const [width, setWidth] = useState(fallback);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => { if (e.contentRect.width) setWidth(Math.max(200, Math.round(e.contentRect.width))); });
    ro.observe(el);
    return () => ro.disconnect();
  }, [ref]);
  return width;
}

interface PlotProps {
  lines: BranchNode[];          // paint order: last is on top
  rootId: string;
  activeId: string;
  width: number;
  height: number;
  at: number;                   // month marked by the vertical line and the dots
  onScrub?: (month: number | null) => void;
  onLineClick?: (id: string) => void;
  hoverLine?: string | null;
  onHoverLine?: (id: string | null) => void;
  lineTitle?: (node: BranchNode) => string;
  scrubOnDrag?: boolean;        // touch: follow the finger and keep the last month when it lifts
  band?: { p25: number[]; p75: number[] };   // current path: middle half of its simulated futures
}

function Plot({ lines, rootId, activeId, width, height, at, onScrub, onLineClick, hoverLine, onHoverLine, lineTitle, scrubOnDrag, band }: PlotProps) {
  const m = useT();
  const n = Math.max(1, ...lines.map((l) => l.res.series.net_worth.length));
  const values = lines.flatMap((l) => l.res.series.net_worth).concat(band?.p25 ?? [], band?.p75 ?? []);
  const lo = Math.min(0, ...values), hi = Math.max(0, ...values);
  const pad = (hi - lo) * 0.06 || 1000;
  const ticks = niceTicks(lo - pad, hi + pad);
  const yMin = Math.min(lo - pad, ticks[0]), yMax = Math.max(hi + pad, ticks[ticks.length - 1]);
  const plotW = width - PAD.left - PAD.right, plotH = height - PAD.top - PAD.bottom;
  const x = (i: number) => PAD.left + (i / Math.max(1, n - 1)) * plotW;
  const y = (v: number) => PAD.top + (1 - (v - yMin) / (yMax - yMin)) * plotH;
  const d = (series: number[]) => series.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join("");
  const compact = numberFormat({ notation: "compact", maximumFractionDigits: 1 });
  const years: number[] = [];
  for (let i = 0; i < n; i += n > 72 ? 24 : 12) years.push(i);
  const atM = Math.min(at, n - 1);

  function scrub(e: PointerEvent<SVGSVGElement>) {
    if (!onScrub) return;
    const r = e.currentTarget.getBoundingClientRect();
    const i = Math.round(((e.clientX - r.left - PAD.left) / plotW) * (n - 1));
    if (!scrubOnDrag && (i < 0 || i > n - 1)) return onScrub(null);
    onScrub(Math.max(0, Math.min(n - 1, i)));
  }

  return (
    <svg width={width} height={height} role="img" aria-label={m.chart.aria} className={scrubOnDrag ? "pc-scrub" : undefined}
      onPointerDown={scrub} onPointerMove={(e) => { if (!scrubOnDrag || e.pointerType === "mouse" || e.buttons) scrub(e); }}
      onPointerLeave={() => { if (!scrubOnDrag) onScrub?.(null); onHoverLine?.(null); }}>
      <rect className="pc-debt" x={PAD.left} y={y(0)} width={plotW} height={Math.max(0, PAD.top + plotH - y(0))} />
      {ticks.map((v) => <g key={v}>
        <line className={v === 0 ? "pc-zero" : "pc-grid"} x1={PAD.left} x2={PAD.left + plotW} y1={y(v)} y2={y(v)} />
        <text className="pc-tick" x={PAD.left - 6} y={y(v)} textAnchor="end" dominantBaseline="middle">{compact.format(v).replace(/^-/, "−")}</text>
      </g>)}
      {years.map((i) => <text key={i} className="pc-tick" x={x(i)} y={height - 6} textAnchor={i ? "middle" : "start"}>
        {monthName(i).slice(-4)}</text>)}
      <line className="pc-now" x1={x(atM)} x2={x(atM)} y1={PAD.top} y2={PAD.top + plotH} />
      {band && <path className="pc-band" fill={lines.find((l) => l.id === activeId)?.colorHex}
        d={`${d(band.p75)}${[...band.p25].map((v, i) => `L${x(i).toFixed(1)},${y(v).toFixed(1)}`).reverse().join("")}Z`} />}

      {lines.map((node) => {
        const role = node.id === rootId ? "base" : node.id === activeId ? "current" : "pinned";
        return <path key={node.id} d={d(node.res.series.net_worth)} stroke={node.colorHex}
          className={`pc-line pc-${role}${hoverLine === node.id ? " pc-hover" : ""}`} />;
      })}
      {lines.filter((l) => l.id !== rootId).map((node) => (
        <circle key={node.id} className="pc-fork" r={3} fill={node.colorHex}
          cx={x(node.forkMonth)} cy={y(node.res.series.net_worth[Math.min(node.forkMonth, n - 1)])} />
      ))}
      {lines.map((node) => (
        <circle key={node.id} cx={x(atM)} cy={y(node.res.series.net_worth[atM])} r={node.id === activeId ? 4 : 3}
          fill={node.colorHex} className="pc-dot" />
      ))}

      {/* Wide invisible strokes make the thin lines easy to click; the baseline is not clickable. */}
      {onLineClick && lines.filter((l) => l.id !== rootId).map((node) => (
        <path key={node.id} d={d(node.res.series.net_worth)} className="pc-hit"
          onClick={() => onLineClick(node.id)}
          onPointerEnter={() => onHoverLine?.(node.id)} onPointerLeave={() => onHoverLine?.(null)}>
          {lineTitle && <title>{lineTitle(node)}</title>}
        </path>
      ))}
    </svg>
  );
}

/** One legend row: swatch, name and status, value and difference from the baseline, then a control. */
function LegendRow({ node, isBase, status, value, delta, hover, muted, children }: {
  node: BranchNode; isBase: boolean; status: string; value: number; delta: number;
  hover?: boolean; muted?: boolean; children?: ReactNode;
}) {
  const m = useT();
  const francs = numberFormat({ maximumFractionDigits: 0 });
  const chf = (v: number) => `CHF ${francs.format(Math.round(v)).replace(/^-/, "−")}`;
  const signed = (v: number) => `${v >= 0 ? "+" : "−"}CHF ${francs.format(Math.abs(Math.round(v)))}`;
  return <li className={[hover && "pc-hover", muted && "pc-muted"].filter(Boolean).join(" ") || undefined}>
    <span className={`pc-swatch${isBase ? " pc-swatch-base" : ""}`} style={{ color: node.colorHex }} aria-hidden="true" />
    <span className="pc-name"><strong>{isBase ? m.common.baseline : node.label}</strong><small>{status}</small></span>
    <span className="pc-value">
      <strong className={value < 0 ? "neg" : undefined}>{chf(value)}</strong>
      {!isBase && <small>{m.chart.vsBaseline(signed(delta))}</small>}
    </span>
    {children || <span className="pc-pin-spacer" />}
  </li>;
}

// ---------------------------------------------------------------- desktop card

function DesktopPathChart({ nodes, rootId, activeId, pinned, onTogglePin, month }: Props) {
  const m = useT();
  const box = useRef<HTMLDivElement>(null);
  const width = useWidth(box);
  const [hoverMonth, setHoverMonth] = useState<number | null>(null);
  const [hoverLine, setHoverLine] = useState<string | null>(null);

  // Paint order: baseline under pins under the current path.
  const lines = [rootId, ...pinned.filter((id) => id !== activeId && id !== rootId && nodes[id])]
    .concat(activeId !== rootId && nodes[activeId] ? [activeId] : []).map((id) => nodes[id]);
  const n = nodes[rootId].res.series.net_worth.length;
  const at = Math.min(hoverMonth ?? month, n - 1);
  const baseAt = nodes[rootId].res.series.net_worth[at];
  const name = (node: BranchNode) => (node.id === rootId ? m.common.baseline : node.label);
  const pinLabel = (node: BranchNode) => (pinned.includes(node.id) ? m.chart.unpin(name(node)) : m.chart.pin(name(node)));
  const band = useBands(nodes[activeId]?.res)?.net_worth;

  return (
    <section className="state-section path-chart" aria-labelledby="path-chart-title">
      <h3 id="path-chart-title"><ChartLine aria-hidden="true" />{m.chart.title}</h3>
      <p className="path-chart-sub">{m.chart.subtitle}</p>
      <div ref={box} className="path-chart-plot">
        <Plot lines={lines} rootId={rootId} activeId={activeId} width={width} height={190} at={at}
          onScrub={setHoverMonth} onLineClick={onTogglePin} hoverLine={hoverLine} onHoverLine={setHoverLine} lineTitle={pinLabel} band={band} />
      </div>
      <div className="path-chart-at">{monthName(at)}</div>
      <ul className="path-chart-legend">
        {[...lines].reverse().map((node) => {
          const isBase = node.id === rootId, isPinned = pinned.includes(node.id);
          const v = node.res.series.net_worth[at];
          const status = isBase ? m.chart.alwaysShown : node.id === activeId
            ? (isPinned ? `${m.chart.current} · ${m.chart.pinned}` : m.chart.current) : m.chart.pinned;
          return <LegendRow key={node.id} node={node} isBase={isBase} status={status} value={v} delta={v - baseAt} hover={hoverLine === node.id}>
            {!isBase && <button type="button" className="pc-pin" aria-pressed={isPinned} aria-label={pinLabel(node)} title={pinLabel(node)}
              onClick={() => onTogglePin(node.id)}>
              {isPinned ? <PinOff size={15} aria-hidden="true" /> : <Pin size={15} aria-hidden="true" />}
            </button>}
          </LegendRow>;
        })}
      </ul>
      <p className="path-chart-hint">{band && <>{m.chart.band} </>}{lines.length > 1 ? m.chart.hint : m.chart.empty}</p>
    </section>
  );
}

// ---------------------------------------------------------------- mobile: preview button + full screen

function MobilePathChart({ nodes, rootId, activeId, month }: Props) {
  const m = useT();
  const preview = useRef<HTMLDivElement>(null);
  const previewWidth = useWidth(preview);
  const full = useRef<HTMLDialogElement>(null);
  const fullBox = useRef<HTMLDivElement>(null);
  const fullWidth = useWidth(fullBox, 360);
  const [open, setOpen] = useState(false);
  const [hidden, setHidden] = useState<Set<string>>(() => new Set());
  const [scrub, setScrub] = useState<number | null>(null);
  const [fullHeight, setFullHeight] = useState(300);

  useEffect(() => {
    if (!open) return;
    const fit = () => setFullHeight(Math.round(Math.max(200, Math.min(440, window.innerHeight * 0.42))));
    fit();
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  }, [open]);

  // Paint order: baseline, other paths, current path on top.
  const all = Object.values(nodes);
  const ordered = [nodes[rootId], ...all.filter((x) => x.id !== rootId && x.id !== activeId),
    ...(activeId !== rootId && nodes[activeId] ? [nodes[activeId]] : [])];
  const visible = ordered.filter((x) => x.id === rootId || !hidden.has(x.id));
  const previewLines = ordered.filter((x) => x.id === rootId || x.id === activeId);
  const n = nodes[rootId].res.series.net_worth.length;
  const at = Math.min(scrub ?? month, n - 1);
  const baseAt = nodes[rootId].res.series.net_worth[at];
  const band = useBands(nodes[activeId]?.res)?.net_worth;
  const toggle = (id: string) => setHidden((s) => { const next = new Set(s); if (!next.delete(id)) next.add(id); return next; });

  function show() { setScrub(null); setOpen(true); full.current?.showModal(); }

  return <>
    <section className="state-section path-chart">
      <button type="button" className="pc-open" onClick={show} aria-haspopup="dialog">
        <h3><ChartLine aria-hidden="true" />{m.chart.title}<Maximize2 className="pc-open-icon" aria-hidden="true" /></h3>
        <div ref={preview} className="path-chart-plot" aria-hidden="true">
          <Plot lines={previewLines} rootId={rootId} activeId={activeId} width={previewWidth} height={140} at={Math.min(month, n - 1)} />
        </div>
        <span className="path-chart-hint">{m.chart.openFull(all.length)}</span>
      </button>
    </section>

    <dialog ref={full} className="pc-full" aria-labelledby="pc-full-title" onClose={() => setOpen(false)}>
      <div className="pc-full-body">
        <header>
          <div><span className="sheet-date">{monthName(at)}</span><h2 id="pc-full-title">{m.chart.allPaths}</h2></div>
          <button type="button" className="sheet-close" aria-label={m.chart.close} onClick={() => full.current?.close()}><X size={20} /></button>
        </header>
        <p className="path-chart-sub">{m.chart.subtitle} {band && <>{m.chart.band} </>}{m.chart.scrub}</p>
        <div ref={fullBox} className="path-chart-plot pc-full-plot">
          {open && <Plot lines={visible} rootId={rootId} activeId={activeId} width={fullWidth} height={fullHeight} at={at}
            onScrub={setScrub} scrubOnDrag band={band} />}
        </div>
        <ul className="path-chart-legend pc-full-legend">
          {[...ordered].reverse().map((node) => {
            const isBase = node.id === rootId, on = isBase || !hidden.has(node.id);
            const v = node.res.series.net_worth[at];
            const status = isBase ? m.chart.alwaysShown : node.id === activeId ? m.chart.current : m.chart.otherPath;
            return <LegendRow key={node.id} node={node} isBase={isBase} status={status} value={v} delta={v - baseAt} muted={!on}>
              {!isBase && <label className="pc-switch">
                <input type="checkbox" role="switch" checked={on} onChange={() => toggle(node.id)} aria-label={m.chart.show(node.label)} />
                <span aria-hidden="true" />
              </label>}
            </LegendRow>;
          })}
        </ul>
      </div>
    </dialog>
  </>;
}
