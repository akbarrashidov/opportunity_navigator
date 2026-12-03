import { useState } from "react";
import { Link } from "react-router-dom";
import { post } from "../api";
import { useAuth } from "../auth";
import { Flag, Icon } from "../components/Icons";
import { Deadline, fmtDate } from "../components/ui";

function Step({ s, onToggle }) {
  const [open, setOpen] = useState(false);
  return (
    <li className={`pstep ${s.done ? "done" : ""}`}>
      <button className="chk" onClick={() => onToggle(s)} aria-label={s.done ? "Bekor qilish" : "Bajarildi"}>
        {s.done && <Icon name="check" size={14} strokeWidth={2.6} />}
      </button>
      <div className="pstep-body" onClick={() => s.description && setOpen((v) => !v)}>
        <b>{s.title}</b>
        <div className="pstep-meta">
          <span>{fmtDate(s.due_date)}</span>
          {s.hours ? <span>· {s.hours} soat</span> : null}
          {!s.done && <span className="coin">+{s.coins} 🪙</span>}
        </div>
        {open && s.description && <p>{s.description}</p>}
      </div>
      {s.description && (
        <button className="icon-btn" onClick={() => setOpen((v) => !v)} aria-label="Batafsil">
          <Icon name="chevron-down" size={16} className={open ? "flip-v" : ""} />
        </button>
      )}
    </li>
  );
}

function Assessment({ p }) {
  const [open, setOpen] = useState(false);
  if (p.feasible === null || (!p.assessment && p.feasible !== false)) return null;
  const bad = p.feasible === false;
  return (
    <div className={`assess ${bad ? "bad" : "ok"}`}>
      <div className="assess-head">
        <Icon name={bad ? "info" : "sparkle"} size={16} />
        <b>{bad ? "Bu yilgi muddatga ulgurilmaydi — reja keyingi qabulga tuzildi" : "AI bahosi"}</b>
      </div>
      {p.assessment && (
        <>
          <p className={open ? "" : "clamp"}>{p.assessment}</p>
          {p.assessment.length > 220 && (
            <button className="linkish small" onClick={() => setOpen((v) => !v)}>{open ? "Yig'ish" : "To'liq o'qish"}</button>
          )}
        </>
      )}
    </div>
  );
}

export default function Plans() {
  const { me, ready, openLogin, setPlans, refresh } = useAuth();
  const [toast, setToast] = useState("");
  const toggle = async (s) => {
    const d = await post(`me/steps/${s.id}/`, { done: !s.done });
    setPlans(d.plans);
    if (d.delta > 0) setToast(`+${d.delta} 🪙 · jami ${d.coins}`);
    else if (d.delta < 0) setToast(`${d.delta} 🪙`);
    refresh();
    setTimeout(() => setToast(""), 2500);
  };
  const remove = async (p) => {
    if (window.confirm(`«${p.grant.title}» rejasini o'chirasizmi?`)) setPlans((await post(`me/plans/${p.id}/`, undefined, "DELETE")).plans);
  };

  return (
    <div className="page">
      <div className="container">
        <div className="phead">
          <div><h1>Mening rejam</h1></div>
          {me && <span className="coin-pill">🪙 {me.profile.coins} coin</span>}
        </div>
        {!ready ? null : !me ? (
          <div className="card empty">
            <button className="btn btn-primary" onClick={openLogin}><Icon name="send" size="sm" /> Telegram orqali kirish</button>
          </div>
        ) : !me.plans.length ? (
          <div className="card empty">
            <p>Hali reja yo'q. Grant sahifasida «Rejaga qo'shish»ni bosing — AI sizga mos reja tuzadi.</p>
            <Link to="/grants" className="btn btn-primary btn-sm"><Icon name="award" size="sm" /> Grant tanlash</Link>
          </div>
        ) : (
          <div className="plans">
            {me.plans.map((p) => {
              const done = p.steps.filter((s) => s.done).length;
              return (
                <div key={p.id} className="card plan-card">
                  <div className="plan-top">
                    <Link to={`/grants/${p.grant.id}`} className="plan-title"><Flag iso2={p.grant.country_iso2} size={16} /> {p.grant.title}</Link>
                    <button className="icon-btn" onClick={() => remove(p)} title="O'chirish"><Icon name="close" size={16} /></button>
                  </div>
                  <div className="plan-meta"><Deadline date={p.deadline} /><span className="muted small">{done}/{p.steps.length} bajarildi</span></div>
                  <div className="progress"><i style={{ width: `${p.steps.length ? (done / p.steps.length) * 100 : 0}%` }} /></div>
                  <Assessment p={p} />
                  <ul className="psteps">{p.steps.map((s) => <Step key={s.id} s={s} onToggle={toggle} />)}</ul>
                </div>
              );
            })}
          </div>
        )}
      </div>
      {toast && <div className="toast">{toast}</div>}
    </div>
  );
}
