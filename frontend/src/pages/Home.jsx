import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { post } from "../api";
import { useAuth } from "../auth";
import { Flag, Icon } from "../components/Icons";
import { Deadline, GrantCard, LEVELS, Skeleton, useMeta } from "../components/ui";

function greeting() {
  const h = new Date().getHours();
  return h < 6 ? "Xayrli tun" : h < 12 ? "Xayrli tong" : h < 18 ? "Xayrli kun" : "Xayrli kech";
}
const editProfile = () => window.dispatchEvent(new Event("open-profile"));

export default function Home() {
  const { me } = useAuth();
  const meta = useMeta();
  const p = me.profile;
  const [match, setMatch] = useState(null);

  useEffect(() => {
    post("match/", p).then(setMatch).catch(() => setMatch({ count: 0, results: [] }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [JSON.stringify(p)]);

  const first = (p.full_name || p.username || "").split(" ")[0];
  const field = meta?.fields.find((f) => f.key === p.field)?.label;
  const incomplete = !p.level || !p.field || !p.ielts;
  const full = match?.results.filter((g) => g.coverage === "full").length ?? 0;
  const tasks = useMemo(() => me.plans.flatMap((pl) => pl.steps.filter((s) => !s.done).map((s) => ({ ...s, grant: pl.grant })))
    .sort((a, b) => a.due_date.localeCompare(b.due_date)).slice(0, 4), [me.plans]);

  return (
    <div className="page dash">
      <header className="dash-hello">
        <h1>{greeting()}{first ? `, ${first}` : ""}</h1>
        <div className="profile-chips">
          {p.level && <span className="chip">{LEVELS[p.level]}</span>}
          {field && <span className="chip">{field}</span>}
          {p.ielts && <span className="chip">IELTS {p.ielts}</span>}
          {p.gpa && <span className="chip">GPA {p.gpa}</span>}
          {p.budget_usd_month && <span className="chip">${p.budget_usd_month}/oy</span>}
          {p.countries.map((c) => <span key={c} className="chip chip-flag"><Flag iso2={c} size={12} /> {c}</span>)}
          <button className="chip chip-edit" onClick={editProfile}><Icon name="user" size={13} /> Tahrirlash</button>
        </div>
      </header>

      {incomplete && (
        <button className="banner" onClick={editProfile}>
          <Icon name="info" size={18} /> Profilni to'ldiring — grantlar aniqroq moslanadi <Icon name="arrow-right" size={16} />
        </button>
      )}

      <div className="kpis kpis-3">
        <Link to="/grants?match=1" className="card kpi">
          <span className="stat-ic blue"><Icon name="award" /></span>
          <div><b>{match ? match.count : "—"}</b><span>sizga mos grant</span></div>
        </Link>
        <Link to="/grants?match=1" className="card kpi">
          <span className="stat-ic green"><Icon name="verified" /></span>
          <div><b>{match ? full : "—"}</b><span>to'liq qoplanadigan</span></div>
        </Link>
        <Link to="/plans" className="card kpi">
          <span className="stat-ic violet"><Icon name="calendar" /></span>
          <div><b>{me.plans.length}</b><span>rejadagi grant</span></div>
        </Link>
      </div>

      {tasks.length > 0 && (
        <section className="section-block">
          <div className="section-row">
            <h2 className="sec">Yaqin vazifalar</h2>
            <Link to="/plans" className="btn btn-ghost btn-sm">Reja <Icon name="arrow-right" size="sm" /></Link>
          </div>
          <div className="card task-row">
            {tasks.map((t) => (
              <Link key={t.id} to="/plans" className="task">
                <b>{t.title}</b>
                <small>{t.grant.title}</small>
                <Deadline date={t.due_date} />
              </Link>
            ))}
          </div>
        </section>
      )}

      <section className="section-block">
        <div className="section-row">
          <h2 className="sec">Sizga mos grantlar</h2>
          <Link to="/grants?match=1" className="btn btn-ghost btn-sm">Hammasi <Icon name="arrow-right" size="sm" /></Link>
        </div>
        {!match ? <Skeleton h={240} n={6} /> : match.results.length ? (
          <div className="grid grid-3">{match.results.slice(0, 6).map((g) => <GrantCard key={g.id} g={g} />)}</div>
        ) : (
          <div className="card empty">
            <p>Profilingiz bo'yicha hozircha grant topilmadi.</p>
            <button className="btn btn-soft btn-sm" onClick={editProfile}>Profilni o'zgartirish</button>
          </div>
        )}
      </section>
    </div>
  );
}
