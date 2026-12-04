import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ArrowUp, ChevronDown, ChevronLeft, ChevronRight, Globe2, Lightbulb, LineChart, LoaderCircle, Route, Wallet, MapPin } from "lucide-react";
import { UbsploreLogo } from "./components/UbsploreLogo";
import { ProfileStart } from "./components/ProfileStart";
import { MobileJourney } from "./components/MobileJourney";
import { useMobileLayout } from "./components/mobileLayout";
import { FinancialSidebar } from "./components/FinancialSidebar";
import { IsometricCanvas } from "./components/IsometricCanvas";
import {
  api,
  type ProfileListItem,
  type Twin,
} from "./connector/api";
import { resolveDecision, type Template } from "./connector/decide";
import {
  BRANCH_COLORS,
  fetchPlanResults,
  type BranchNode,
} from "./connector/engine";
import { monthName, setTwin, T } from "./connector/twin";
import { loadGoalOdds } from "./components/useStateRanges";
import { buildIsoLayout, type PathCell } from "./iso/layoutTree";
import { t, useLang, useT, type Messages } from "./i18n";

const MOVE_TEMPLATES = ["work_now", "master", "master_parttime", "abroad", "frugal", "invest_monthly", "gap", "nowork"] as const;
const quickMoves = (m: Messages): { label: string; template: Template; prompt: string }[] =>
  MOVE_TEMPLATES.map((template) => ({ template, ...m.app.quickMoves[template] }));
const employment = (m: Messages, status: string) => m.common.employment[status] ?? status.replace(/_/g, " ");

const HORIZON = 120;
const MONTHS_PER_TILE = 6;
const LAST_STEP = Math.ceil(HORIZON / MONTHS_PER_TILE) - 1;
const MOBILE_VIEWS = [
  { id: "map", icon: Route },
  { id: "state", icon: Wallet },
  { id: "compare", icon: LineChart },
  { id: "world", icon: Globe2 },
] as const;
const INITIAL_ZOOM = { delta: 1, seq: 0 };

export default function App() {
  useLang(); // re-render the whole tree when the language changes
  const [start, setStart] = useState<ProfileListItem | null>(null);
  const [personal, setPersonal] = useState<ProfileListItem | null>(null);
  if (!start) return <ProfileStart personal={personal} onStart={p => {
    if (p.profile_id === "personal") setPersonal(p);
    setStart(p);
  }} />;
  return <Explorer start={start} personal={personal} onHome={() => setStart(null)} />;
}

function Explorer({ start, personal, onHome }: {
  start: ProfileListItem; personal: ProfileListItem | null; onHome: () => void;
}) {
  const m = useT();
  const QUICK_MOVES = useMemo(() => quickMoves(m), [m]);
  const [catalog, setCatalog] = useState<ProfileListItem[]>([]);
  const profiles = useMemo(() => Array.from(new Map(
    [start, ...(personal ? [personal] : []), ...catalog].map(p => [p.profile_id, p])
  ).values()), [start, personal, catalog]);
  const [selectedProfileId, setSelectedProfileId] = useState(start.profile_id);
  const [profileMenuOpen, setProfileMenuOpen] = useState(false);
  const profilePickerRef = useRef<HTMLDivElement | null>(null);
  const [twin, setTwinState] = useState<Twin | null>(null);
  const [centerSignal, setCenterSignal] = useState(1);

  const [nodes, setNodes] = useState<Record<string, BranchNode>>({});
  const rootId = "baseline";
  const [activeNodeId, setActiveNodeId] = useState(rootId);
  const [pinned, setPinned] = useState<string[]>([]);
  const togglePin = useCallback((id: string) =>
    setPinned((list) => (list.includes(id) ? list.filter((p) => p !== id) : [...list, id])), []);
  const [currentMonth, setCurrentMonth] = useState(0);

  const mobile = useMobileLayout();
  const [mapOpen, setMapOpen] = useState(true);
  const [financeTab, setFinanceTab] = useState<"state" | "compare" | "world">("state");
  const contentRef = useRef<HTMLDivElement>(null);
  const mobileView = mapOpen ? "map" : financeTab;

  const [ideasOpen, setIdeasOpen] = useState(false);
  const [promptText, setPromptText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadProfile = useCallback(async (pid: string) => {
    setBusy(true);
    setError(null);
    setTwinState(null);
    setNodes({});
    setPinned([]);
    setPromptText("");
    try {
      const [h, tw, reg, exs] = await Promise.all([
        api.health(),
        api.twin(pid),
        api.assumptions(),
        api.examples(),
      ]);

      // Run baseline ("Carry on as today") via POST /compare to obtain start_month & series
      const baseCmp = await api.compare(pid, [{ id: "baseline", name: "Baseline", actions: [] }], HORIZON);
      const basePlan = baseCmp.plans[0];
      setTwin(tw, baseCmp.start_month, HORIZON, reg, exs, Boolean(h.ai));
      setTwinState(tw);

      const rootNode: BranchNode = {
        id: rootId,
        parentId: null,
        forkMonth: 0,
        label: t().app.baselineOf(tw.identity.display_name),
        city: tw.identity.city,
        country: (tw.identity.country as "CH" | "DE" | "UK") || "CH",
        colorHex: BRANCH_COLORS[0],
        actions: [],
        overrides: {},
        goals: [],
        limits: [],
        added: [
          {
            text: !tw.identity.synthetic ? "Starting figures from your profile." : `Observed baseline from synthetic ledger (${tw.diagnostics.months_observed} months, reconciled ±CHF ${tw.diagnostics.reconciliation_max_abs_diff_chf.toFixed(2)}).`,
            source: tw.identity.synthetic ? "observed" : "user",
            source_label: "your data",
          },
        ],
        origin: "continue",
        promptText: t().app.carryOn,
        read: tw.identity.synthetic ? "Observed baseline trajectory" : "Your starting trajectory",
        notes: tw.notes,
        res: basePlan,
      };

      setNodes({ [rootId]: rootNode });
      setActiveNodeId(rootId);
      setCurrentMonth(0);
      setCenterSignal((s) => s + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    api
      .profiles(25, 0)
      .then((res) => setCatalog(res.items))
      .catch(console.error);
  }, []);

  useEffect(() => {
    loadProfile(selectedProfileId);
  }, [selectedProfileId, loadProfile]);

  useEffect(() => {
    if (!profileMenuOpen) return;
    const onOutside = (e: MouseEvent) => {
      if (profilePickerRef.current && !profilePickerRef.current.contains(e.target as Node)) {
        setProfileMenuOpen(false);
      }
    };
    window.addEventListener("mousedown", onOutside);
    return () => window.removeEventListener("mousedown", onOutside);
  }, [profileMenuOpen]);

  const layout = useMemo(() => {
    if (!nodes[rootId]) return null;
    return buildIsoLayout(nodes, rootId, HORIZON, MONTHS_PER_TILE);
  }, [nodes]);

  // The map shows each branch's simulated range and goal flags, so every branch needs its futures,
  // not just the one open in the sidebar.
  useEffect(() => {
    for (const node of Object.values(nodes)) void loadGoalOdds(T.pid, node);
  }, [nodes]);

  const activeNode = nodes[activeNodeId] ?? nodes[rootId] ?? null;
  const currentStep = Math.min(LAST_STEP, Math.floor(currentMonth / MONTHS_PER_TILE));

  const currentCellKey = useMemo(() => {
    if (!layout || !activeNode) return "0,0";
    const direct = layout.nodeStepToKey.get(`${activeNode.id}:${currentStep}`);
    if (direct) return direct;
    let cursor: BranchNode | undefined = activeNode;
    while (cursor?.parentId) {
      const pKey = layout.nodeStepToKey.get(`${cursor.parentId}:${currentStep}`);
      if (pKey) return pKey;
      cursor = nodes[cursor.parentId];
    }
    return layout.nodeStepToKey.get(`${rootId}:0`) ?? "0,0";
  }, [layout, activeNode, nodes, currentStep]);

  const stepTimeline = useCallback(
    (deltaSteps: number) => {
      if (!activeNode) return;
      const nextStep = Math.max(0, Math.min(LAST_STEP, currentStep + deltaSteps));
      const nextMonth = nextStep * MONTHS_PER_TILE;
      setCurrentMonth(nextMonth);
      let path = activeNode;
      while (path.parentId && nextMonth < path.forkMonth) path = nodes[path.parentId];
      setActiveNodeId(path.id);
    },
    [activeNode, currentStep, nodes]
  );

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (document.querySelector("dialog[open]") || tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (e.key === "ArrowRight" || e.key === "ArrowUp" || e.key === "d" || e.key === "w") {
        e.preventDefault();
        stepTimeline(1);
      } else if (e.key === "ArrowLeft" || e.key === "ArrowDown" || e.key === "a" || e.key === "s") {
        e.preventDefault();
        stepTimeline(-1);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [stepTimeline]);

  const handleArriveCell = useCallback((cell: PathCell) => {
    setActiveNodeId(cell.nodeId);
    setCurrentMonth(cell.month);
  }, []);

  /** A goal added from the sidebar is not a decision: it joins every branch, and each branch is re-simulated. */
  const handleAddGoal = async (text: string) => {
    if (!twin) return;
    if (busy) throw new Error(t().app.simulating);
    setBusy(true);
    try {
      await addGoal(twin, text);
    } finally {
      setBusy(false);
    }
  };
  const addGoal = async (twin: Twin, text: string) => {
    const known = new Set([...twin.goals, ...Object.values(nodes).flatMap((n) => n.goals)].map((g) => g.name.trim().toLowerCase()));
    const fresh = (await api.goals(text)).goals.filter((g) => !known.has(g.name.trim().toLowerCase()));
    if (!fresh.length) throw new Error(t().goals.duplicate);
    const list = Object.values(nodes).map((n) => ({ ...n, goals: [...n.goals, ...fresh] }));
    const results = await fetchPlanResults(
      list.map((n) => ({ key: n.id, actions: n.actions, overrides: n.overrides, goals: n.goals, limits: n.limits })));
    // Merge into the tree as it is now, so nothing created or loaded in the meantime is overwritten.
    setNodes((now) => Object.fromEntries(Object.values(now).map((n) => {
      const res = results.get(n.id);
      return [n.id, res ? { ...n, goals: [...n.goals, ...fresh], res } : n];
    })));
  };

  /** A limit in the person's own words, checked on every path. */
  const handleAddLimit = async (text: string) => {
    if (busy) throw new Error(t().app.simulating);
    setBusy(true);
    try {
      const known = new Set(Object.values(nodes).flatMap((n) => n.limits).map((l) => l.label.trim().toLowerCase()));
      const fresh = (await api.limits(text)).limits.filter((l) => !known.has(l.label.trim().toLowerCase()));
      if (!fresh.length) throw new Error(t().limits.duplicate);
      const results = await fetchPlanResults(Object.values(nodes).map((n) => (
        { key: n.id, actions: n.actions, overrides: n.overrides, goals: n.goals, limits: [...n.limits, ...fresh] })));
      setNodes((now) => Object.fromEntries(Object.values(now).map((n) => {
        const res = results.get(n.id);
        return [n.id, res ? { ...n, limits: [...n.limits, ...fresh], res } : n];
      })));
    } finally {
      setBusy(false);
    }
  };

  const handleCreateBranch = async (textOverride?: string, explicitTemplate?: Template) => {
    const text = (textOverride ?? promptText).trim();
    if (!activeNode || !text || busy) return;
    setIdeasOpen(false);
    setBusy(true);
    setError(null);
    try {
      const outcome = await resolveDecision(text, activeNode, currentMonth, explicitTemplate);
      if (outcome.kind === "refuse") {
        setError(`${outcome.title}: ${outcome.lines.join(" ")}`);
        return;
      }

      const idx = Object.keys(nodes).length;
      const newId = `branch_${idx}_${Date.now().toString(36).slice(-4)}`;
      const newNode: BranchNode = {
        id: newId,
        parentId: activeNode.id,
        forkMonth: currentMonth,
        label: outcome.label,
        city: outcome.city,
        country: outcome.country,
        colorHex: BRANCH_COLORS[idx % BRANCH_COLORS.length],
        actions: outcome.actions,
        overrides: outcome.overrides,
        goals: outcome.goals,
        limits: outcome.limits,
        added: outcome.added,
        origin: outcome.origin,
        promptText: text,
        read: outcome.read,
        notes: outcome.notes,
        res: outcome.res,
      };

      setNodes((prev) => ({ ...prev, [newId]: newNode }));
      setActiveNodeId(newId);
      setCurrentMonth(Math.min(currentStep + 1, LAST_STEP) * MONTHS_PER_TILE);
      setPromptText("");
      return true as const;
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="app-shell" data-mobile-view={mobileView}>
      {mobile && <header className="mobile-masthead">
        <UbsploreLogo />
        {activeNode && <label className="profile-location mobile-profile-picker">
          <MapPin size={14} aria-hidden="true" />{activeNode.city}<ChevronDown size={13} aria-hidden="true" />
          <select aria-label={m.app.chooseCaseStudy} value={selectedProfileId} disabled={busy || !profiles.length}
            onChange={e => e.target.value === "home" ? onHome() : setSelectedProfileId(e.target.value)}>
            <option value="home">{m.app.chooseCharacter}</option>
            {profiles.map(p => <option key={p.profile_id} value={p.profile_id}>
              {p.display_name} · {m.common.ageShort(p.age_at_start)} · {p.city} · {employment(m, p.employment_status)}
            </option>)}
          </select>
        </label>}
      </header>}
      <div className="app-content" ref={contentRef}>
        <main className="workspace">
          <div className="canvas-column">
            {layout && activeNode ? (
              <IsometricCanvas
                mobile={mobile}
                nodes={nodes}
                rootId={rootId}
                activeNodeId={activeNode.id}
                layout={layout}
                currentCellKey={currentCellKey}
                currentMonth={currentMonth}
                onArriveCell={handleArriveCell}
                centerSignal={centerSignal}
                fitSignal={0}
                zoomSignal={INITIAL_ZOOM}
              />
            ) : (
              <div className="iso-loading" role="status">
                {error ? <div>{error}<button type="button" onClick={() => loadProfile(selectedProfileId)}>{m.app.retryConnection}</button><button type="button" onClick={onHome}>{m.app.backToStart}</button></div>
                  : m.app.connecting}
              </div>
            )}

            {activeNode && mobile && <MobileJourney node={activeNode} nodes={nodes} month={currentMonth}
              step={currentStep} lastStep={LAST_STEP} monthsPerStep={MONTHS_PER_TILE} onStep={stepTimeline}
              onPath={id => { setActiveNodeId(id); setCurrentMonth(m => Math.max(m, nodes[id].forkMonth)); }}
              moves={QUICK_MOVES} prompt={promptText} onPrompt={setPromptText} onCreate={handleCreateBranch}
              busy={busy} error={error} clearError={() => setError(null)} />}
            {activeNode && !mobile && (
              <div className="command-deck">
                <div className="timeline-row">
                  <div className="pos-badge">
                    <span className="dot" style={{ background: activeNode.colorHex }} />
                    <div className="profile-picker" ref={profilePickerRef}>
                      <button
                        type="button"
                        className="pos-trigger"
                        title={m.app.changeCaseStudy}
                        aria-expanded={profileMenuOpen}
                        aria-haspopup="listbox"
                        disabled={busy || profiles.length === 0}
                        onClick={() => setProfileMenuOpen((o) => !o)}
                      >
                        <strong>{activeNode.label}</strong>
                        <ChevronDown size={13} aria-hidden="true" />
                      </button>
                      {profileMenuOpen && profiles.length > 0 && (
                        <div className="profile-menu" role="listbox" aria-label={m.app.caseStudies}>
                          <button className="profile-option" role="option" aria-selected={false} onClick={onHome}>{m.app.chooseCharacter}</button>
                          {profiles.map((p) => {
                            const isSelected = p.profile_id === selectedProfileId;
                            return (
                              <button
                                key={p.profile_id}
                                type="button"
                                role="option"
                                aria-selected={isSelected}
                                className={isSelected ? "profile-option active" : "profile-option"}
                                onClick={() => {
                                  setProfileMenuOpen(false);
                                  if (p.profile_id !== selectedProfileId) {
                                    setSelectedProfileId(p.profile_id);
                                  }
                                }}
                              >
                                <span className="profile-name">{p.display_name}</span>
                                <span className="profile-meta">
                                  {m.common.ageShort(p.age_at_start)} · {p.city} · {employment(m, p.employment_status)}
                                </span>
                              </button>
                            );
                          })}
                        </div>
                      )}
                    </div>
                    <span className="mono">{monthName(currentMonth)} · {m.app.monthOf(currentMonth + 1, HORIZON)}</span>
                  </div>
                  <div className="timeline-actions" role="group" aria-label={m.app.timelineNav}>
                    <button type="button" aria-label={m.common.previous} disabled={currentStep === 0} onClick={() => stepTimeline(-1)}>
                      <ChevronLeft size={14} aria-hidden="true" /> <span>{m.common.previous}</span>
                    </button>
                    <button type="button" aria-label={m.common.forward} disabled={currentStep === LAST_STEP} onClick={() => stepTimeline(1)}>
                      <span>{m.common.forward}</span> <ChevronRight size={14} aria-hidden="true" />
                    </button>
                  </div>
                </div>

                <form
                  className="prompt-bar"
                  onSubmit={(e) => {
                    e.preventDefault();
                    handleCreateBranch();
                  }}
                >
                  <input
                    type="text"
                    value={promptText}
                    onChange={(e) => setPromptText(e.target.value)}
                    aria-label={m.app.promptLabel}
                    placeholder={m.app.promptPlaceholder}
                    disabled={busy}
                  />
                  <button type="button" className="ideas-toggle" aria-expanded={ideasOpen}
                    aria-controls="scenario-ideas" onClick={() => setIdeasOpen(open => !open)}>
                    <Lightbulb size={15} aria-hidden="true" /> {m.app.ideas}
                  </button>
                  <button type="submit" className="branch-submit" disabled={busy || !promptText.trim()}
                    aria-label={busy ? m.app.simulating : m.app.createScenario} title={busy ? m.app.simulatingShort : m.app.createScenario}>
                    {busy ? <LoaderCircle size={17} className="prompt-spinner" /> : <ArrowUp size={18} />}
                  </button>
                </form>

                <div id="scenario-ideas" className="quick-chips" hidden={!ideasOpen}>
                  {QUICK_MOVES.map((q) => (
                    <button
                      key={q.template}
                      type="button"
                      className="chip"
                      disabled={busy}
                      onClick={() => handleCreateBranch(q.prompt, q.template)}
                    >
                      {q.label}
                    </button>
                  ))}
                </div>

                {error && <div className="deck-error">{error}</div>}
              </div>
            )}
          </div>

          {twin && activeNode && (
            <FinancialSidebar
              tab={financeTab}
              setTab={setFinanceTab}
              twin={twin}
              activeNode={activeNode}
              currentMonth={currentMonth}
              nodes={nodes}
              rootId={rootId}
              pinned={pinned}
              onTogglePin={togglePin}
              onAddGoal={handleAddGoal}
              onAddLimit={handleAddLimit}
            />
          )}
        </main>

        <footer className="footer-bar">
          <span>
            {twin?.identity.synthetic === false ? m.app.footerPersonal : m.app.footerSynthetic} · {m.app.footerRest}
          </span>
        </footer>
      </div>
      {activeNode && <nav className="mobile-nav" aria-label={m.app.viewsLabel}>
        {MOBILE_VIEWS.map(({ id, icon: Icon }) => (
          <button key={id} type="button" aria-pressed={mobileView === id} onClick={() => {
            setMapOpen(id === "map");
            if (id !== "map") setFinanceTab(id);
            contentRef.current?.scrollTo(0, 0);
          }}>
            <Icon size={20} aria-hidden="true" />{m.app.views[id]}
          </button>
        ))}
      </nav>}
    </div>
  );
}
