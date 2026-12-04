import { LANGUAGES, setLang, useLang, useT } from "../i18n";

export function LanguagePicker() {
  const lang = useLang();
  const m = useT();
  return <div className="lang-picker" role="group" aria-label={m.start.language}>
    {LANGUAGES.map(l => <button key={l.id} type="button" lang={l.id} title={l.name} aria-label={l.name}
      aria-pressed={l.id === lang} onClick={() => setLang(l.id)}>{l.short}</button>)}
  </div>;
}
