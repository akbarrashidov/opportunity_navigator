import { useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Icon } from "../components/Icons";
import { ErrorBox, FactList, GrantCard, RankBadge, Skeleton, flag, useApi, useMeta } from "../components/ui";

export default function CountryDetail() {
  const { id } = useParams();
  const meta = useMeta();
  const c = useApi(`countries/${id}/`);
  const facts = useApi(`countries/${id}/facts/`);
  const unis = useApi(`universities/?country=${id}&limit=200`);
  const grants = useApi(`grants/?country=${id}&limit=60`);
  const groups = meta?.compare_groups || [];
  const [tab, setTab] = useState("cost");

  const shown = useMemo(() => {
    const g = groups.find((x) => x.key === tab);
    if (!facts.data || !g) return null;
    return { facts: facts.data.facts.filter((f) => g.attrs.includes(f.attribute)), missing: [] };
  }, [facts.data, tab, groups]);

  if (c.error) return <div className="page container"><ErrorBox error={c.error} /></div>;
  const d = c.data;

  return (
    <div className="page">
      <div className="container">
        <div className="country-head">
          <span className="flag-xl">{d && flag(d.iso2, 40)}</span>
          <div>
            <h1>{d?.name_uz || "…"}</h1>
            <div className="ch-stats">
              {d?.monthly_cost_usd && <span><Icon name="wallet" size={15} /> ~${Math.round(d.monthly_cost_usd)} / oy</span>}
              <span><Icon name="cap" size={15} /> {unis.data?.count ?? "…"} universitet</span>
              <span><Icon name="award" size={15} /> {grants.data?.count ?? "…"} grant</span>
            </div>
          </div>
        </div>

        <div className="tabs">
          {groups.map((g) => <button key={g.key} className={tab === g.key ? "on" : ""} onClick={() => setTab(g.key)}>{g.label}</button>)}
          <button className={tab === "unis" ? "on" : ""} onClick={() => setTab("unis")}>Universitetlar</button>
          <button className={tab === "grants" ? "on" : ""} onClick={() => setTab("grants")}>Grantlar</button>
        </div>

        <div className="tab-body">
          {tab === "unis" ? (
            unis.loading ? <Skeleton h={60} n={6} cls="grid" /> : (
              <div className="card row-list">
                {unis.data.results.map((u) => (
                  <Link key={u.id} to={`/universities/${u.id}`} className="row-item uni-row">
                    <RankBadge rank={u.world_rank} />
                    <div>
                      <b>{u.title}</b>
                      <small>{u.city_name}</small>
                      {u.fields?.length > 0 && <div className="mini-chips">{u.fields.slice(0, 5).map((k) => <span key={k}>{meta?.fields.find((x) => x.key === k)?.label || k}</span>)}</div>}
                    </div>
                    <Icon name="arrow-right" size="sm" className="muted" />
                  </Link>
                ))}
                {!unis.data.results.length && <div className="empty">Universitetlar hali qo'shilmagan.</div>}
              </div>
            )
          ) : tab === "grants" ? (
            grants.loading ? <Skeleton h={230} n={3} /> : (
              grants.data.results.length
                ? <div className="grid grid-3">{grants.data.results.map((g) => <GrantCard key={g.id} g={g} />)}</div>
                : <div className="card empty">O'zbekistonliklarga ochiq grant hali topilmagan.</div>
            )
          ) : (
            <div className="facts-narrow">
              {facts.loading || !shown ? <Skeleton h={90} n={4} cls="grid" /> : facts.error ? <ErrorBox error={facts.error} /> : <FactList {...shown} />}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
