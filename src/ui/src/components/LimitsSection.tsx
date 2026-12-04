import { useState, type FormEvent } from "react";
import { Plus, ShieldCheck, X } from "lucide-react";
import type { BranchNode } from "../connector/engine";
import { monthIndex, monthName } from "../connector/twin";
import { useT } from "../i18n";
import { useLimitShares } from "./useStateRanges";

interface Props {
  node: BranchNode;
  /** Adds the limit, written in the person's own words, to every path; rejects with a message to show. */
  onAdd: (text: string) => Promise<void>;
}

/** Limits the person wrote in their own words. The engine only checks them: it never bends the path to fit. */
export function LimitsSection({ node, onAdd }: Props) {
  const tr = useT();
  const [adding, setAdding] = useState(false);
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const shares = useLimitShares(node.res);
  const results = node.res.constraints ?? [];
  const bank = node.res.lending_checks ?? [];
  const pct = (v: number) => Math.round(v * 100);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving || !text.trim()) return;
    setSaving(true);
    setError("");
    try {
      await onAdd(text.trim());
      setText("");
      setAdding(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : tr.limits.failed);
    } finally { setSaving(false); }
  }

  return (
    <section className="state-section">
      <h3><ShieldCheck size={16} /> {tr.limits.title}
        <button className="state-add" aria-label={tr.limits.add} aria-expanded={adding}
          onClick={() => { setAdding((open) => !open); setError(""); }}>
          {adding ? <X size={15} aria-hidden="true" /> : <Plus size={15} aria-hidden="true" />}
        </button>
      </h3>
      {adding && <form className="state-goal-form" onSubmit={submit} aria-busy={saving}>
        <input autoFocus required minLength={3} maxLength={500} disabled={saving} value={text}
          aria-label={tr.limits.inputLabel} placeholder={tr.limits.placeholder}
          onChange={(event) => setText(event.target.value)} />
        <button type="submit" disabled={saving}>{saving ? tr.limits.adding : tr.limits.submit}</button>
        {error && <p className="state-status" role="alert">{error}</p>}
      </form>}
      {results.length ? <ul className="state-limits">
        {results.map((r) => {
          const from = monthIndex(r.first_breach_month);
          const share = shares?.[r.id];
          return <li key={r.id} className={r.met ? "met" : "broken"}>
            <span className="state-limit-name"><i aria-hidden="true" />{r.label}</span>
            <small>
              {r.met || from === null ? tr.limits.met : tr.limits.brokenFrom(monthName(from))}
              {share !== undefined && <> · {tr.limits.inFutures(Math.round(share * 100))}</>}
            </small>
          </li>;
        })}
      </ul> : !adding && !bank.length && <p className="state-status">{tr.limits.empty}</p>}
      {bank.length > 0 && <ul className="state-limits state-bank">
        {bank.map((c) => {
          const ok = c.affordable && c.own_funds_met;
          return <li key={c.asset + c.month} className={ok ? "met" : "broken"}>
            <span className="state-limit-name"><i aria-hidden="true" />{tr.limits.bankTitle(c.asset)}</span>
            <small>{ok ? tr.limits.bankOk : tr.limits.bankNo}</small>
            <small>{c.cost_share === null ? tr.limits.bankNoIncome
              : tr.limits.bankCost(pct(c.cost_share), pct(c.max_cost_share))}{c.income_estimated && ` ${tr.limits.bankEstimated}`}</small>
            <small>{tr.limits.bankOwn(pct(c.own_funds_share), pct(c.min_own_funds_share))}</small>
          </li>;
        })}
      </ul>}
    </section>
  );
}
