import { useEffect, useRef, useState, type FormEvent } from "react";
import { ArrowLeft, ArrowRight, Check, ChevronRight, Flag, MapPin, Search, UserRoundPlus, UsersRound } from "lucide-react";
import { api, registerPersonalProfile, type PreparedProfile, type ProfileListItem, type ProfilesResponse } from "../connector/api";
import { numberFormat, useLang, useT } from "../i18n";
import { LanguagePicker } from "./LanguagePicker";
import { UbsploreLogo } from "./UbsploreLogo";
import "./onboarding.css";

const pageSize = 12;
const francs = () => numberFormat({ style: "currency", currency: "CHF", maximumFractionDigits: 2 });
type Start = (profile: ProfileListItem) => void;

type SelectionProps = { onStart: Start; personal: ProfileListItem | null };

function Catalogue({ onStart, personal }: SelectionProps) {
  const m = useT();
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<ProfilesResponse | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    let current = true;
    const timer = window.setTimeout(() => {
      api.profiles(pageSize, offset, query.trim()).then(data => {
        if (current) setResult(data);
      }, () => { if (current) setError(true); });
    }, 150);
    return () => { current = false; window.clearTimeout(timer); };
  }, [query, offset, attempt]);
  function reset() { setResult(null); setError(false); }
  function page(next: number) { reset(); setOffset(next); }
  return <>
    <div className="catalogue-head">
      <h1>{m.start.catalogueTitle}</h1>
      <label className="start-search"><Search size={19} />
        <input type="search" aria-label={m.start.search} placeholder={m.start.search} value={query}
          onChange={e => { reset(); setOffset(0); setQuery(e.target.value); }} />
      </label>
    </div>
    {personal && !offset && [personal.display_name, personal.city].some(value => value.toLowerCase().includes(query.trim().toLowerCase())) &&
      <div className="start-list"><button onClick={() => onStart(personal)}>
        <span><strong>{personal.display_name}</strong><small>{m.start.yourProfile} · {personal.city}</small></span><ChevronRight size={18} />
      </button></div>}
    {error ? <div role="alert">{m.start.loadError} <button className="start-link" onClick={() => { reset(); setAttempt(a => a + 1); }}>{m.common.retry}</button></div>
      : !result ? <p role="status">{m.start.loading}</p>
      : <>
        {result.total === 0 && <p role="status">{m.start.empty}</p>}
        <div className="start-list">{result.items.map(p => <button key={p.profile_id} onClick={() => onStart(p)}>
          <span className="catalogue-avatar" aria-hidden="true">{p.display_name.trim().slice(0, 1)}</span>
          <span><strong>{p.display_name}</strong><small>{m.common.ageCity(p.age_at_start, p.city)}</small></span><ChevronRight size={18} />
        </button>)}</div>
        {result.total > pageSize && <div className="start-pages">
          <button aria-label={m.start.prevPage} disabled={!offset} onClick={() => page(offset - pageSize)}><ArrowLeft size={18} /></button>
          <span>{m.start.pageRange(offset + 1, Math.min(offset + pageSize, result.total), result.total)}</span>
          <button aria-label={m.start.nextPage} disabled={offset + pageSize >= result.total} onClick={() => page(offset + pageSize)}><ArrowRight size={18} /></button>
        </div>}
      </>}
  </>;
}

export function ProfileStart({ onStart, personal }: SelectionProps) {
  const lang = useLang();
  const m = useT();
  const [screen, setScreen] = useState<"choice" | "form" | "existing" | "review">("choice");
  const [name, setName] = useState("");
  const [age, setAge] = useState("");
  const [residence, setResidence] = useState("");
  const [details, setDetails] = useState("");
  const [goals, setGoals] = useState("");
  const [prepared, setPrepared] = useState<PreparedProfile | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const main = useRef<HTMLElement>(null);
  useEffect(() => { main.current?.scrollTo(0, 0); main.current?.focus({ preventScroll: true }); }, [screen]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setError("");
    if (!name.trim() || !residence.trim()) { setError(m.start.missing); return; }
    setBusy(true);
    try {
      const data = await api.prepareProfile({ name: name.trim(), age: Number(age), residence: residence.trim(), details: details.trim(), goals: goals.trim() });
      setPrepared(data);
      setScreen("review");
    } catch (e) {
      setError(e instanceof Error ? e.message : m.start.prepareFailed);
    } finally { setBusy(false); }
  }

  function enter() {
    if (!prepared) return;
    registerPersonalProfile(prepared);
    const id = prepared.twin.identity;
    onStart({ profile_id: id.profile_id, display_name: id.display_name, age_at_start: id.age, city: id.city,
      canton: id.canton, employment_status: id.employment_status, household_type: id.household_type });
  }

  const twin = prepared?.twin;
  return <main ref={main} tabIndex={-1} className="profile-start" lang={lang}>
    <div className="start-wrap">
      <header className="start-brand"><UbsploreLogo /><LanguagePicker /></header>
      <section className="start-card" data-screen={screen}>
        {screen !== "choice" && <button className="start-back" disabled={busy}
          onClick={() => { setError(""); setScreen(screen === "review" ? "form" : "choice"); }}>
          <ArrowLeft size={16} /> {screen === "review" ? m.start.editDetails : m.common.back}
        </button>}
        {screen === "choice" && <>
          <div className="start-village" aria-hidden="true" />
          <div className="start-intro">
            <h1>{m.start.choiceTitle}</h1>
            <p>{m.start.choiceLead}</p>
            <div className="start-choices">
              <button className="start-choice" onClick={() => setScreen("form")}><UserRoundPlus />
                <span><strong>{m.start.newTitle}</strong><small>{m.start.newHint}</small></span><ArrowRight size={19} /></button>
              <button className="start-choice" onClick={() => setScreen("existing")}><UsersRound />
                <span><strong>{m.start.existingTitle}</strong><small>{m.start.existingHint}</small></span><ArrowRight size={19} /></button>
            </div>
          </div>
        </>}
        {screen === "existing" && <Catalogue onStart={onStart} personal={personal} />}
        {screen === "form" && <>
          <h1>{m.start.formTitle}</h1>
          <form onSubmit={submit} aria-busy={busy}>
            <fieldset disabled={busy}>
              <div className="start-fields">
                <h2>{m.start.personal}</h2>
                <label>{m.start.name}<input required maxLength={120} autoComplete="given-name" value={name} onChange={e => setName(e.target.value)} /></label>
                <div className="start-pair">
                  <label>{m.start.age}<input type="number" required min={1} max={120} step={1} inputMode="numeric" value={age} onChange={e => setAge(e.target.value)} /></label>
                  <label>{m.start.residence}<input required maxLength={120} autoComplete="address-level2" placeholder={m.start.residencePlaceholder} value={residence} onChange={e => setResidence(e.target.value)} /></label>
                </div>
              </div>
              <div className="start-fields">
                <h2>{m.start.finances}</h2>
                <label>{m.start.situation} <small>{m.start.optional}</small>
                  <textarea rows={4} maxLength={4000} value={details} onChange={e => setDetails(e.target.value)}
                    aria-describedby="finance-help" placeholder={m.start.situationPlaceholder} /></label>
                <p id="finance-help">{m.start.situationHelp}</p>
              </div>
              <div className="start-fields start-wide">
                <h2>{m.goals.startTitle}</h2>
                <label>{m.goals.startQuestion} <small>{m.start.optional}</small>
                  <textarea rows={3} maxLength={2000} value={goals} onChange={e => setGoals(e.target.value)}
                    aria-describedby="goals-help" placeholder={m.goals.startPlaceholder} /></label>
                <p id="goals-help">{m.goals.startHelp}</p>
              </div>
              <div className="start-submit">
                {error && <p className="start-error" role="alert">{error}</p>}
                <button className="start-primary" type="submit">{busy ? m.start.preparing : m.start.check}<ArrowRight size={18} /></button>
              </div>
            </fieldset>
          </form>
        </>}
        {screen === "review" && twin && <>
          <div>
            <h1>{m.start.reviewTitle(twin.identity.display_name)}</h1>
            <p className="start-place"><MapPin size={16} />{m.common.ageCity(twin.identity.age, twin.identity.city)}</p>
          </div>
          <div className="start-totals">
            <section>
              <h2>{m.start.startingWealth}</h2>
              <dl className="start-figures">
                {([
                  [m.start.cash, twin.buckets.cash.value], [m.start.investments, twin.buckets.investments.value],
                  [m.start.pension, twin.buckets.pension.value], [m.start.debts, twin.buckets.debts.reduce((sum, d) => sum + d.principal_chf, 0)],
                ] as const).map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{francs().format(value)}</dd></div>)}
              </dl>
            </section>
            <section>
              <h2>{m.start.monthlyBudget}</h2>
              <dl className="start-figures">
                <div><dt>{m.start.incomePerMonth}</dt><dd>{francs().format(twin.diagnostics.avg_monthly_income_chf)}</dd></div>
                <div><dt>{m.start.expensesPerMonth}</dt><dd>{francs().format(twin.diagnostics.avg_monthly_expenses_chf)}</dd></div>
              </dl>
            </section>
          </div>
          {twin.goals.length > 0 && <section className="start-goals">
            <h2>{m.goals.reviewTitle}</h2>
            <ul>{twin.goals.map(g => <li key={g.goal_id}><Flag size={16} aria-hidden="true" />{g.name}</li>)}</ul>
          </section>}
          <div className="start-review-actions">
            <div>
              <p>{m.start.zeroNote}</p>
              {prepared?.profile.finances.items.some(item => item.kind === "net_worth") &&
                !prepared.profile.finances.items.some(item => item.kind === "cash") && <p>{m.start.netWorthNote}</p>}
            </div>
            <button className="start-primary" onClick={enter}>{m.start.enter}<Check size={18} /></button>
          </div>
        </>}
      </section>
    </div>
  </main>;
}
