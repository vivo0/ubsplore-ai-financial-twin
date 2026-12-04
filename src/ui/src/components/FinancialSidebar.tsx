import React, { useState, type FormEvent } from "react";
import { Flag, GitBranch, Globe2, LineChart, Plus, UserRound, X } from "lucide-react";
import { goalOdds, useStateRanges } from "./useStateRanges";
import { WorldPanel } from "./WorldPanel";
import { MonthlyFinances } from "./MonthlyFinances";
import { PathChart } from "./PathChart";
import { LimitsSection } from "./LimitsSection";
import { WhyDifferent } from "./WhyDifferent";
import type { Twin } from "../connector/api";
import type { BranchNode } from "../connector/engine";
import { T, monthName } from "../connector/twin";
import { numberFormat, useT } from "../i18n";
import { goalColor } from "../iso/goalFlags";

interface Props {
  tab: "state" | "compare" | "world";
  setTab: (tab: "state" | "compare" | "world") => void;
  twin: Twin;
  activeNode: BranchNode;
  currentMonth: number;
  nodes: Record<string, BranchNode>;
  rootId: string;
  pinned: string[];
  onTogglePin: (id: string) => void;
  /** Adds the goal to every branch; rejects with a message to show when it cannot be read. */
  onAddGoal: (text: string) => Promise<void>;
  /** Adds the limit to every branch; rejects with a message to show when it cannot be read. */
  onAddLimit: (text: string) => Promise<void>;
}

export const FinancialSidebar: React.FC<Props> = ({
  tab,
  setTab,
  twin,
  activeNode,
  currentMonth,
  nodes,
  rootId,
  pinned,
  onTogglePin,
  onAddGoal,
  onAddLimit,
}) => {
  const tr = useT();
  const [adding, setAdding] = useState(false);
  const [goalText, setGoalText] = useState("");
  const [goalError, setGoalError] = useState("");
  const [saving, setSaving] = useState(false);
  async function submitGoal(event: FormEvent) {
    event.preventDefault();
    if (saving || !goalText.trim()) return;
    setSaving(true);
    setGoalError("");
    try {
      await onAddGoal(goalText.trim());
      setGoalText("");
      setAdding(false);
    } catch (error) {
      setGoalError(error instanceof Error ? error.message : tr.goals.failed);
    } finally { setSaving(false); }
  }
  const { range, retry } = useStateRanges(twin.identity.profile_id, activeNode, tab === "state");
  const goals = [...twin.goals, ...activeNode.goals];
  const s = activeNode.res.series;
  const m = Math.min(currentMonth, s.month.length - 1);

  return (
    <aside className="sidebar">
      <div className="sidebar-tabs">
        <button aria-pressed={tab === "state"} className={tab === "state" ? "active" : ""} onClick={() => setTab("state")}>
          <UserRound size={16} aria-hidden="true" /> {tr.sidebar.state}
        </button>
        <button aria-pressed={tab === "compare"} className={tab === "compare" ? "active" : ""} onClick={() => setTab("compare")}>
          <LineChart size={16} aria-hidden="true" /> {tr.sidebar.compare}
        </button>
        <button aria-pressed={tab === "world"} className={tab === "world" ? "active" : ""} onClick={() => setTab("world")}>
          <Globe2 size={16} aria-hidden="true" /> {tr.sidebar.world}
        </button>
      </div>

      <div className="sidebar-body">
        {tab === "state" && (
          <>
            <header className="state-person">
              <span className="finance-path"><GitBranch size={13} />{activeNode.parentId ? activeNode.label : tr.common.baseline}</span>
              <span className="state-month">{monthName(m)}</span>
              <h2>{twin.identity.display_name}</h2>
              <p>{tr.sidebar.age(Math.floor(T.age0 + m / 12))} · {activeNode.city}</p>
            </header>

            <section className="state-section">
              <h3><Flag size={16} /> {tr.goals.title}
                <button className="state-add" aria-label={tr.goals.add} aria-expanded={adding}
                  onClick={() => { setAdding(open => !open); setGoalError(""); }}>
                  {adding ? <X size={15} aria-hidden="true" /> : <Plus size={15} aria-hidden="true" />}
                </button>
              </h3>
              {adding && <form className="state-goal-form" onSubmit={submitGoal} aria-busy={saving}>
                <input autoFocus required minLength={3} maxLength={500} disabled={saving} value={goalText}
                  aria-label={tr.goals.inputLabel} placeholder={tr.goals.placeholder}
                  onChange={event => setGoalText(event.target.value)} />
                <button type="submit" disabled={saving}>{saving ? tr.goals.adding : tr.goals.submit}</button>
                {goalError && <p className="state-status" role="alert">{goalError}</p>}
              </form>}
              {goals.length ? <ul className="state-goals">
                {goals.map((g, index) => {
                  const share = goalOdds(activeNode.res, g.name, m);
                  return <li key={g.goal_id}>
                    <span className="state-goal-name"><i style={{ background: goalColor(index) }} aria-hidden="true" />{g.name}</span>
                    <span className="state-goal-bar" aria-hidden="true"><i style={{ width: `${(share ?? 0) * 100}%`, background: goalColor(index) }} /></span>
                    <small>{share === undefined ? (range === null ? tr.goals.unavailable : tr.goals.calculating)
                      : tr.goals.reachedBy(monthName(m), Math.round(share * 100))}</small>
                  </li>;
                })}
              </ul> : !adding && <p className="state-status">{tr.goals.empty}</p>}
            </section>

            <LimitsSection node={activeNode} onAdd={onAddLimit} />

            {range ? (
              <MonthlyFinances occupation={twin.identity.employment_status} bands={range.bands}
                month={m} />
            ) : <p className="state-status" role="status">{range === null
              ? <>{tr.sidebar.rangesUnavailable} <button onClick={retry}>{tr.common.retry}</button></>
              : tr.sidebar.calculating}</p>}

            {range && <footer className="state-range-footer">
              {tr.sidebar.rangesFooter(numberFormat().format(range.worlds))}
            </footer>}
          </>
        )}

        {tab === "compare" && nodes[rootId] && <PathChart nodes={nodes} rootId={rootId} activeId={activeNode.id}
          pinned={pinned} onTogglePin={onTogglePin} month={m} />}
        {tab === "compare" && nodes[rootId] && activeNode.id !== rootId && <WhyDifferent
          profileId={twin.identity.profile_id} base={nodes[rootId]} node={activeNode} month={m} />}
        {tab === "world" && <WorldPanel horizon={s.month.length} month={m} overrides={activeNode.overrides} />}
      </div>
    </aside>
  );
};
