import { useEffect, useState } from "react";
import { Scale } from "lucide-react";
import { api, type Attribution } from "../connector/api";
import type { BranchNode } from "../connector/engine";
import { monthName } from "../connector/twin";
import { numberFormat, useT } from "../i18n";
import { statePlan } from "./statePlan";

interface Props {
  profileId: string;
  base: BranchNode;
  node: BranchNode;
  month: number;
}

const cache = new Map<string, Promise<Attribution>>();

/** Why the current path's net worth differs from the baseline at this month, line by line. The engine does the
 *  split as an accounting identity: the rows add up to the total, nothing is estimated. */
export function WhyDifferent({ profileId, base, node, month }: Props) {
  const tr = useT();
  const [state, setState] = useState<{ key: string; data: Attribution | null }>();
  const key = JSON.stringify([profileId, statePlan(base), statePlan(node), month]);

  useEffect(() => {
    let active = true;
    // Walking along the path changes the month quickly: wait for it to settle before asking.
    const timer = window.setTimeout(() => {
      let request = cache.get(key);
      if (!request) {
        request = api.attribution(profileId, statePlan(base), statePlan(node), month, node.res.series.month.length);
        cache.set(key, request);
        request.catch(() => cache.delete(key));
      }
      request.then((data) => active && setState({ key, data }), () => active && setState({ key, data: null }));
    }, 250);
    return () => { active = false; window.clearTimeout(timer); };
  }, [key]);

  const data = state?.key === key ? state.data : undefined;
  const francs = numberFormat({ maximumFractionDigits: 0 });
  const signed = (v: number) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${francs.format(Math.abs(Math.round(v)))}`;
  const rows = data?.net_worth.by_group ?? [];
  const widest = Math.max(1, ...rows.map((r) => Math.abs(r.delta)));

  return (
    <section className="state-section why-different">
      <h3><Scale size={16} /> {tr.why.title}</h3>
      {data === undefined ? <p className="state-status" role="status">{tr.why.loading}</p>
        : data === null ? <p className="state-status">{tr.why.unavailable}</p>
        : !rows.length ? <p className="state-status">{tr.why.same(monthName(month))}</p>
        : <>
          <p className="why-total">{tr.why.total(monthName(month))} <strong>CHF {signed(data.net_worth.total_delta)}</strong></p>
          <ul className="why-rows">
            {rows.map((r) => <li key={r.group}>
              <span>{tr.why.groups[r.group as keyof typeof tr.why.groups] ?? r.group}</span>
              <strong className={r.delta < 0 ? "neg" : "pos"}>{signed(r.delta)}</strong>
              <i aria-hidden="true"><b className={r.delta < 0 ? "neg" : "pos"} style={{ width: `${(Math.abs(r.delta) / widest) * 100}%` }} /></i>
            </li>)}
          </ul>
          <p className="state-status">{tr.why.note}</p>
        </>}
    </section>
  );
}
