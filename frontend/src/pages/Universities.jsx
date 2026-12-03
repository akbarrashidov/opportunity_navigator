import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { get, qs } from "../api";
import { Flag, Icon } from "../components/Icons";
import { ErrorBox, Pager, RankBadge, Skeleton, useApi, useMeta } from "../components/ui";
import { FSelect } from "./Grants";

const LIMIT = 30;

export default function Universities() {
  const meta = useMeta();
  const countries = useApi("countries/").data || [];
  const [sp, setSp] = useSearchParams();
  const f = { country: sp.get("country") || "", q: sp.get("q") || "", field: sp.get("field") || "", ordering: sp.get("ordering") || "" };
  const offset = Number(sp.get("offset") || 0);
  const [q, setQ] = useState(f.q);
  const [state, setState] = useState({ loading: true, data: null, error: null });
  const fieldLabel = (k) => meta?.fields.find((x) => x.key === k)?.label || k;

  const set = (patch) => {
    const next = new URLSearchParams(sp);
    Object.entries(patch).forEach(([k, v]) => (v ? next.set(k, v) : next.delete(k)));
    if (!("offset" in patch)) next.delete("offset");
    setSp(next, { replace: true });
  };

  useEffect(() => {
    let alive = true;
    setState((s) => ({ ...s, loading: true }));
    get(`universities/${qs({ ...f, limit: LIMIT, offset: offset || undefined })}`)
      .then((data) => alive && setState({ loading: false, data, error: null }))
      .catch((error) => alive && setState({ loading: false, data: null, error }));
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sp.toString()]);

  return (
    <div className="page">
      <div className="container">
        <div className="phead"><div><h1>Universitetlar</h1></div></div>
        <div className="filterbar card">
          <div className="fb-row">
            <form className="fsearch" onSubmit={(e) => { e.preventDefault(); set({ q }); }}>
              <Icon name="search" size={17} />
              <input value={q} onChange={(e) => setQ(e.target.value)} onBlur={() => q !== f.q && set({ q })} placeholder="Universitet yoki shahar nomi" />
            </form>
          </div>
          <div className="fb-selects fb-3">
            <FSelect icon="globe" label="Davlat" value={f.country} onChange={(v) => set({ country: v })}>
              <option value="">Barcha davlatlar</option>
              {countries.filter((c) => c.universities_count).map((c) => <option key={c.iso2} value={c.iso2}>{c.name_uz} ({c.universities_count})</option>)}
            </FSelect>
            <FSelect icon="cap" label="Yo'nalish" value={f.field} onChange={(v) => set({ field: v })}>
              <option value="">Barcha yo'nalishlar</option>
              {meta?.fields.map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}
            </FSelect>
            <FSelect icon="award" label="Saralash" value={f.ordering} onChange={(v) => set({ ordering: v })}>
              <option value="">Dunyo reytingi bo'yicha</option>
              <option value="name">Nomi bo'yicha</option>
            </FSelect>
          </div>
        </div>
        <div className="results-bar"><span className="count">{state.data ? <><b>{state.data.count}</b> ta universitet</> : "Qidirilmoqda…"}</span></div>
        {state.error ? <ErrorBox error={state.error} /> : state.loading ? <Skeleton h={84} n={8} cls="grid" /> : (
          <div className="card row-list">
            {state.data.results.map((u) => (
              <Link key={u.id} to={`/universities/${u.id}`} className="row-item uni-row">
                <RankBadge rank={u.world_rank} />
                <div>
                  <b className="with-flag"><Flag iso2={u.country_iso2} size={14} /> {u.title}</b>
                  <small>{[u.city_name, u.country_name].filter(Boolean).join(", ")}</small>
                  {u.fields?.length > 0 && (
                    <div className="mini-chips">{u.fields.slice(0, 5).map((k) => <span key={k}>{fieldLabel(k)}</span>)}{u.fields.length > 5 && <span>+{u.fields.length - 5}</span>}</div>
                  )}
                </div>
                <Icon name="arrow-right" size="sm" className="muted" />
              </Link>
            ))}
            {!state.data.results.length && <div className="empty">Hech narsa topilmadi.</div>}
          </div>
        )}
        {state.data && <Pager count={state.data.count} limit={LIMIT} offset={offset} onChange={(o) => set({ offset: String(o) })} />}
      </div>
    </div>
  );
}
