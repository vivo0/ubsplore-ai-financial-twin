import { useRef, type CSSProperties } from "react";
import { ArrowRight, ArrowUpRight, BriefcaseBusiness, CalendarDays, ChartNoAxesCombined, ChevronDown, ChevronLeft, ChevronRight, Coffee, GitBranch, GraduationCap, Landmark, LoaderCircle, Plane, Wallet, X } from "lucide-react";
import type { BranchNode } from "../connector/engine";
import type { Template } from "../connector/decide";
import { monthName } from "../connector/twin";
import { numberFormat, useT } from "../i18n";
import { rangeText, useBands } from "./useStateRanges";

const icons: Partial<Record<Template, typeof GitBranch>> = { work_now: BriefcaseBusiness, master: GraduationCap, master_parttime: Landmark, abroad: Plane,
  frugal: Wallet, invest_monthly: ChartNoAxesCombined, gap: CalendarDays, nowork: Coffee };
interface Props {
  node: BranchNode;
  nodes: Record<string, BranchNode>;
  month: number;
  step: number;
  lastStep: number;
  monthsPerStep: number;
  onStep: (delta: number) => void;
  onPath: (id: string) => void;
  moves: { label: string; prompt: string; template: Template }[];
  prompt: string;
  onPrompt: (text: string) => void;
  onCreate: (text?: string, template?: Template) => Promise<true | undefined>;
  busy: boolean;
  error: string | null;
  clearError: () => void;
}

export function MobileJourney({ node, nodes, month, step, lastStep, monthsPerStep, onStep, onPath,
  moves, prompt, onPrompt, onCreate, busy, error, clearError }: Props) {
  const m = useT();
  const francs = numberFormat({ maximumFractionDigits: 0 });
  const sheet = useRef<HTMLDialogElement>(null);
  const paths = Object.values(nodes);
  const netWorth = node.res.series.net_worth[month];
  const bands = useBands(node.res);   // same range as the Finances tab, once the futures are simulated
  const title = (path: BranchNode) => path.parentId ? path.label : m.common.baseline;
  const create = async (text?: string, template?: Template) => {
    if (await onCreate(text, template)) sheet.current?.close();
  };

  return <>
    <div className="journey-path">
      <GitBranch size={17} aria-hidden="true" />
      {paths.length > 1 ? <>
        <select aria-label={m.mobile.currentPath} value={node.id} onChange={e => onPath(e.target.value)}>
          {paths.map(path => <option key={path.id} value={path.id}>{title(path)}</option>)}
        </select><ChevronDown size={14} aria-hidden="true" />
      </> : <span>{m.common.baseline}</span>}
    </div>
    <section className="journey-card" aria-label={m.mobile.monthCard}>
      <div className="journey-summary">
        <div><span className="metric-label">{m.common.netWorth}</span>
          <p className="journey-value">{bands?.net_worth
            ? rangeText(bands.net_worth, month, (v) => francs.format(Math.round(v)), m.common.range)
            : <><small>CHF</small> {netWorth == null ? "—" : francs.format(netWorth).replace("-", "−")}</>}</p>
        </div>
        <span className="journey-date"><CalendarDays size={15} aria-hidden="true" />{monthName(month)}</span>
      </div>
      <div className="journey-timeline">
        <button type="button" aria-label={m.common.previous} disabled={step === 0} onClick={() => onStep(-1)}><ChevronLeft /></button>
        <div className="journey-track" style={{ "--progress": (100 * step / lastStep) + "%" } as CSSProperties}>
          <input aria-label={m.mobile.timelineMonth} aria-valuetext={monthName(month)} type="range" min="0" max={lastStep}
            value={step} onChange={e => onStep(Number(e.target.value) - step)} />
          <div aria-hidden="true"><span>{monthName(0)}</span><span>{monthName(lastStep * monthsPerStep)}</span></div>
        </div>
        <button type="button" aria-label={m.common.forward} disabled={step === lastStep} onClick={() => onStep(1)}><ChevronRight /></button>
      </div>
      <button type="button" className="scenario-action" onClick={() => { clearError(); sheet.current?.showModal(); }}>
        <GitBranch size={19} /> {m.mobile.explore} <ArrowRight size={18} />
      </button>
    </section>

    <dialog ref={sheet} className="scenario-sheet" aria-labelledby="scenario-title"
      onClick={e => { if (e.target === sheet.current && !busy) sheet.current.close(); }}
      onCancel={e => { if (busy) e.preventDefault(); }}>
      <div className="sheet-content">
        <header><div><span className="sheet-date">{monthName(month)} · {title(node)}</span>
          <h2 id="scenario-title">{m.mobile.whatChanges}</h2></div>
          <button type="button" autoFocus className="sheet-close" aria-label={m.mobile.close} disabled={busy} onClick={() => sheet.current?.close()}><X size={20} /></button>
        </header>
        <form onSubmit={e => { e.preventDefault(); void create(); }}>
          <label htmlFor="mobile-prompt">{m.mobile.describe}</label>
          <div className="sheet-input"><input id="mobile-prompt" type="text" placeholder={m.app.promptPlaceholder} value={prompt}
            disabled={busy} onChange={e => onPrompt(e.target.value)} enterKeyHint="go" />
            <button aria-label={m.app.createScenario} disabled={busy || !prompt.trim()}><ArrowRight size={20} /></button>
          </div>
        </form>
        {busy && <p className="sheet-status" role="status"><LoaderCircle size={16} className="prompt-spinner" />{m.mobile.simulating}</p>}
        {error && <p className="deck-error" role="alert">{error}</p>}
        <h3>{m.mobile.ideas}</h3>
        <div className="sheet-ideas">{moves.map(move => {
          const Icon = icons[move.template] ?? GitBranch;
          return <button key={move.template} type="button" disabled={busy} onClick={() => void create(move.prompt, move.template)}>
            <Icon size={17} /><span>{move.label}</span><ArrowUpRight size={13} />
          </button>;
        })}</div>
      </div>
    </dialog>
  </>;
}
