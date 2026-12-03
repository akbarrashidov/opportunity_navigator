import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { get, loadProfile, post, qs } from "../api";
import { useAuth } from "../auth";
import { Icon } from "../components/Icons";
import { ErrorBox, GrantCard, Pager, Skeleton, useApi, useMeta } from "../components/ui";

const LIMIT = 24;
const IELTS = [4.5, 5, 5.5, 6, 6.5, 7, 7.5, 8];

export function FSelect({ icon, value, onChange, children, label }) {
  return (
    <label className={`fsel ${value ? "on" : ""}`}>
      <Icon name={icon} size={16} />
      <select value={value} onChange={(e) => onChange(e.target.value)} aria-label={label}>{children}</select>
      <Icon name="chevron-down" size={14} className="fsel-caret" />
    </label>
  );
}

export default function Grants() {
  const meta = useMeta();
  const { me, openLogin } = useAuth();
  const countries = useApi("countries/").data || [];
  const [sp, setSp] = useSearchParams();
  const [profile, setProfile] = useState(loadProfile());
  const matchMode = sp.get("match") === "1";
  const f = {
    q: sp.get("q") || "", country: sp.get("country") || "", level: sp.get("level") || "", field: sp.get("field") || "",
    coverage: sp.get("coverage") || "", ielts: sp.get("ielts") || "", ordering: sp.get("ordering") || "",
    offset: Number(sp.get("offset") || 0),
  };
  const [q, setQ] = useState(f.q);
  const [state, setState] = useState({ loading: true, data: null, error: null });

  useEffect(() => {
    const h = () => setProfile(loadProfile());
    window.addEventListener("profile-changed", h);
    return () => window.removeEventListener("profile-changed", h);
  }, []);

  const set = (patch) => {
    const next = new URLSearchParams(sp);
    Object.entries(patch).forEach(([k, v]) => (v !== "" && v !== null && v !== undefined ? next.set(k, v) : next.delete(k)));
    if (!("offset" in patch)) next.delete("offset");
    setSp(next, { replace: true });
  };

  useEffect(() => {
    let alive = true;
    setState((s) => ({ ...s, loading: true }));
    const run = matchMode && profile
      ? post("match/", profile).then((d) => ({ count: d.count, results: d.results.slice(f.offset, f.offset + LIMIT) }))
      : get(`grants/${qs({ ...f, offset: f.offset || undefined, limit: LIMIT })}`);
    run.then((data) => alive && setState({ loading: false, data, error: null }))
      .catch((error) => alive && setState({ loading: false, data: null, error }));
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sp.toString(), matchMode, profile]);

  const toggleMatch = () => {
    if (!matchMode && !profile) return me ? window.dispatchEvent(new Event("open-profile")) : openLogin();
    set({ match: matchMode ? "" : "1" });
  };
  const clear = () => { setQ(""); setSp({}, { replace: true }); };

  const lv = meta?.levels.find((x) => x.key === f.level)?.label;
  const cv = meta?.coverage.find((x) => x.key === f.coverage)?.label;
  const fl = meta?.fields.find((x) => x.key === f.field)?.label;
  const cn = countries.find((c) => c.iso2 === f.country);
  const chips = [
    f.q && ["q", `“${f.q}”`], cn && ["country", cn.name_uz], lv && ["level", lv], cv && ["coverage", cv],
    fl && ["field", fl], f.ielts && ["ielts", `IELTS ${f.ielts} gacha`],
  ].filter(Boolean);

  return (
    <div className="page">
      <div className="container">
        <div className="phead">
          <h1>Grantlar</h1>
        </div>

        <div className="filterbar card">
          <div className="fb-row">
            <form className="fsearch" onSubmit={(e) => { e.preventDefault(); set({ q }); }}>
              <Icon name="search" size={17} />
              <input value={q} onChange={(e) => setQ(e.target.value)} onBlur={() => q !== f.q && set({ q })}
                placeholder="Grant yoki tashkilot nomi: DAAD, Chevening, GKS…" disabled={matchMode} />
            </form>
            <button className={`match-toggle ${matchMode ? "on" : ""}`} onClick={toggleMatch} type="button">
              <Icon name="sparkle" size={16} /> Profilimga mos
            </button>
          </div>
          {!matchMode ? (
            <div className="fb-selects">
              <FSelect icon="globe" label="Davlat" value={f.country} onChange={(v) => set({ country: v })}>
                <option value="">Barcha davlatlar</option>
                {countries.map((c) => <option key={c.iso2} value={c.iso2}>{c.name_uz} ({c.grants_count})</option>)}
              </FSelect>
              <FSelect icon="cap" label="Daraja" value={f.level} onChange={(v) => set({ level: v })}>
                <option value="">Har qanday daraja</option>
                {meta?.levels.map((l) => <option key={l.key} value={l.key}>{l.label}</option>)}
              </FSelect>
              <FSelect icon="award" label="Qoplash" value={f.coverage} onChange={(v) => set({ coverage: v })}>
                <option value="">Har qanday qoplash</option>
                {meta?.coverage.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
              </FSelect>
              <FSelect icon="briefcase" label="Yo'nalish" value={f.field} onChange={(v) => set({ field: v })}>
                <option value="">Barcha yo'nalishlar</option>
                {meta?.fields.map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}
              </FSelect>
              <FSelect icon="check" label="IELTS" value={f.ielts} onChange={(v) => set({ ielts: v })}>
                <option value="">IELTS: istalgan</option>
                {IELTS.map((v) => <option key={v} value={v}>Mening IELTS: {v}</option>)}
              </FSelect>
            </div>
          ) : (
            <div className="fb-note">
              <Icon name="user" size={16} />
              <span>Daraja, yo'nalish, GPA, IELTS, byudjet va tanlangan davlatlaringiz bo'yicha moslandi.</span>
              <button className="linkish" onClick={() => window.dispatchEvent(new Event("open-profile"))}>Profilni o'zgartirish</button>
            </div>
          )}
        </div>

        <div className="results-bar">
          <div className="results-left">
            <span className="count">{state.data ? <><b>{state.data.count}</b> ta natija</> : "Qidirilmoqda…"}</span>
            {!matchMode && chips.map(([k, label]) => (
              <button key={k} className="fchip" onClick={() => { if (k === "q") setQ(""); set({ [k]: "" }); }}>{label} <Icon name="close" size={13} /></button>
            ))}
            {!matchMode && chips.length > 1 && <button className="linkish small" onClick={clear}>Tozalash</button>}
          </div>
          {!matchMode && (
            <FSelect icon="clock" label="Saralash" value={f.ordering} onChange={(v) => set({ ordering: v })}>
              <option value="">Muddat bo'yicha</option>
              <option value="name">Nomi bo'yicha</option>
            </FSelect>
          )}
        </div>

        {state.error ? <ErrorBox error={state.error} /> : state.loading ? <Skeleton h={250} n={6} /> : (
          state.data.results.length ? (
            <div className="grid grid-3">{state.data.results.map((g) => <GrantCard key={g.id} g={g} />)}</div>
          ) : (
            <div className="card empty">
              <p>Bu filtrlar bo'yicha grant topilmadi.</p>
              <button className="btn btn-ghost btn-sm" onClick={clear}>Filtrlarni tozalash</button>
            </div>
          )
        )}
        {state.data && <Pager count={state.data.count} limit={LIMIT} offset={f.offset} onChange={(o) => set({ offset: String(o) })} />}
      </div>
    </div>
  );
}
