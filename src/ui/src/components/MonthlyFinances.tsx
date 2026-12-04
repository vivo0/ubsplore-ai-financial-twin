import { BriefcaseBusiness, ChevronRight, Landmark, Wallet } from "lucide-react";
import { bounds, type MonthlyBands } from "./useStateRanges";
import { numberFormat, t, useT } from "../i18n";

const jobName = (name: string) => t().finances.jobs[name] ?? name;

function labelOf(key: string) {
  const m = t().finances;
  const split = key.indexOf(":");
  const prefix = key.slice(0, split);
  const name = key.slice(split + 1);
  if (prefix === "gross") return m.gross(jobName(name));
  if (prefix === "one_off" && name.endsWith(": purchase costs")) return `${name.slice(0, -16)}: ${m.oneOffs["purchase costs"]}`;
  if (prefix === "one_off") return m.oneOffs[name] ?? name;
  const label = m.categories[name] ?? (name.charAt(0).toUpperCase() + name.slice(1)).replace(/_/g, " ");
  return prefix === "interest" ? m.interest(label) : label;
}

function formatRange([low, high]: [number, number]) {
  const francs = numberFormat({ maximumFractionDigits: 0 });
  const precise = numberFormat({ minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const fmt = low !== high && francs.format(low) === francs.format(high) ? precise : francs;
  const endpoint = (value: number) => fmt.format(value).replace(/^-/, "−");
  return `CHF ${t().common.range(endpoint(low), endpoint(high))}`;
}

interface Item { key: string; label: string; value: [number, number] }

function Breakdown({ title, total, items, empty }: {
  title: string; total?: string; items: Item[]; empty?: string;
}) {
  return <details className="budget-breakdown">
    <summary><ChevronRight size={14} aria-hidden="true" /><span>{title}</span><strong>{total}</strong></summary>
    {items.length ? <dl className="budget-items">
      {items.map(item => <div key={item.key}><dt>{item.label}</dt><dd>{formatRange(item.value)}</dd></div>)}
    </dl> : <p className="state-status budget-empty">{empty}</p>}
  </details>;
}

export function MonthlyFinances({ occupation, bands, month }: {
  occupation: string; bands: MonthlyBands; month: number;
}) {
  const m = useT();
  const amount = (key: string) => formatRange(bounds(bands[key], month));
  const income: Item[] = [], expenses: Item[] = [], other: Item[] = [];
  for (const [key, band] of Object.entries(bands)) {
    if (!band.active[month]) continue;
    const item = { key, label: labelOf(key), value: bounds(band, month) };
    if (key.startsWith("expense:")) expenses.push(item);
    else if (/^(income:|benefit:|gross:)/.test(key) || ["to_pension", "social_contributions", "income_tax", "deductions_abroad"].includes(key)) income.push(item);
    else if (/^(one_off:|interest:)/.test(key)) other.push(item);
  }
  for (const list of [income, expenses]) list.sort((a, b) => b.value[1] - a.value[1]);
  const jobs = income.filter(item => item.key.startsWith("gross:"));
  const support = bands["income:salary_or_support"];
  return <>
    <section className="state-section">
      <h3><BriefcaseBusiness size={16} /> {m.finances.workPay}</h3>
      <dl className="state-rows">
        {jobs.length ? jobs.map(job => <div key={job.key}>
          <dt>{jobName(job.key.slice(6))}<small>{m.finances.grossSalary}</small></dt><dd>{formatRange(job.value)}</dd>
        </div>) : <div><dt>{m.finances.occupation}</dt><dd className="state-occupation">{m.common.employment[occupation] ?? occupation.replace(/_/g, " ")}</dd></div>}
        {(!jobs.length || support?.active[month]) && <div><dt>{m.finances.salaryOrSupport}<small>{m.finances.monthlyNet}</small></dt>
          <dd>{formatRange(support ? bounds(support, month) : [0, 0])}</dd></div>}
      </dl>
    </section>
    <section className="state-section">
      <h3><Wallet size={16} /> {m.finances.monthlyBudget}</h3>
      <Breakdown title={m.finances.netIncome} total={amount("income_net")} items={income} empty={m.finances.noIncome} />
      <Breakdown title={m.finances.expenses} total={amount("expenses")} items={expenses} empty={m.finances.noExpenses} />
      <dl className="state-rows"><div className="state-total"><dt>{m.finances.balance}</dt><dd>{amount("balance")}</dd></div></dl>
      {!!other.length && <Breakdown title={m.finances.outsideBudget} items={other} />}
    </section>
    <section className="state-section">
      <h3><Landmark size={16} /> {m.finances.wealthDebt}</h3>
      <dl className="state-rows">
        <div><dt>{m.finances.availableCash}</dt><dd>{amount("cash")}</dd></div>
        <div><dt>{m.finances.assetsSavings}</dt><dd>{amount("assets_savings")}</dd></div>
        <div><dt>{m.common.debt}</dt><dd>{amount("debt")}</dd></div>
        <div className="state-total"><dt>{m.common.netWorth}</dt><dd>{amount("net_worth")}</dd></div>
      </dl>
    </section>
  </>;
}
