import { useEffect, useState } from "react";
import { Banknote, ChartNoAxesCombined, Coins, type LucideIcon } from "lucide-react";
import { api, type WorldSummary } from "../connector/api";
import { monthName } from "../connector/twin";
import { numberFormat, useT } from "../i18n";

type Metric = keyof WorldSummary["series"];
const groups: { id: "prices" | "rates" | "fx"; icon: LucideIcon; metrics: Metric[] }[] = [
  { id: "prices", icon: Banknote, metrics: ["prices", "wages", "unemployment"] },
  { id: "rates", icon: ChartNoAxesCombined, metrics: ["short_rate", "loan_rate", "equity_return"] },
  { id: "fx", icon: Coins, metrics: ["fx_eur", "fx_usd", "fx_gbp"] },
];

export function WorldPanel({ horizon, month, overrides }: { horizon: number; month: number; overrides: Record<string, number> }) {
  const m = useT();
  const percent = numberFormat({ style: "percent", maximumFractionDigits: 2 });
  const exchange = numberFormat({ minimumFractionDigits: 3, maximumFractionDigits: 3 });
  const [attempt, setAttempt] = useState(0);
  const [data, setData] = useState<WorldSummary | null>();
  useEffect(() => {
    let current = true;
    setData(undefined);
    api.world(horizon, overrides).then(
      value => { if (current) setData(value); },
      () => { if (current) setData(null); },
    );
    return () => { current = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- keyed by value: every branch has its own object
  }, [horizon, attempt, JSON.stringify(overrides)]);

  return <>
    <header className="state-person world-header">
      <span className="state-month">{monthName(month)}</span>
      <h2>{m.world.title}</h2>
      <p>{m.world.lead}</p>
    </header>
    {data ? <>
      {groups.map(group => <section className="state-section" key={group.id}>
        <h3><group.icon aria-hidden="true" />{m.world.groups[group.id]}</h3>
        <dl className="state-rows">
          {group.metrics.map(key => {
            const band = data.series[key];
            const fmt = key.startsWith("fx_") ? exchange : percent;
            const low = fmt.format(band.p25[month]).replace(/^-/, "−");
            const high = fmt.format(band.p75[month]).replace(/^-/, "−");
            return <div key={key}><dt>{m.world.metrics[key]}</dt><dd>{low === high ? low : m.common.range(low, high)}</dd></div>;
          })}
        </dl>
      </section>)}
      <footer className="state-range-footer">
        {m.world.footer(numberFormat().format(data.n_worlds))}
        {data.world_source === "built_in_stress_ensemble" && m.world.stress}
      </footer>
    </> : <p className="state-status" role="status">
      {data === null ? <>{m.world.unavailable} <button onClick={() => setAttempt(n => n + 1)}>{m.common.retry}</button></> : m.world.loading}
    </p>}
  </>;
}
