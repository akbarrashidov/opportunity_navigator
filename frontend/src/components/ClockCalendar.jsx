import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../auth";
import { Icon } from "./Icons";

const MONTHS = ["Yanvar", "Fevral", "Mart", "Aprel", "May", "Iyun", "Iyul", "Avgust", "Sentabr", "Oktabr", "Noyabr", "Dekabr"];
const MON_S = ["yan", "fev", "mar", "apr", "may", "iyn", "iyl", "avg", "sen", "okt", "noy", "dek"];
const WD = ["Yakshanba", "Dushanba", "Seshanba", "Chorshanba", "Payshanba", "Juma", "Shanba"];
const WD_S = ["Du", "Se", "Ch", "Pa", "Ju", "Sh", "Ya"];
const pad = (n) => String(n).padStart(2, "0");
const local = (k) => new Date(`${k}T00:00:00`);
const iso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

function useNow() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(t);
  }, []);
  return now;
}

export default function ClockCalendar() {
  const { me } = useAuth();
  const now = useNow();
  const [open, setOpen] = useState(false);
  const [view, setView] = useState(() => new Date(now.getFullYear(), now.getMonth(), 1));
  const [sel, setSel] = useState(() => iso(new Date()));
  const ref = useRef(null);

  // Everything with a date: plan steps + the grant application deadline itself.
  const events = useMemo(() => {
    const m = {};
    for (const pl of me?.plans || []) {
      for (const s of pl.steps) (m[s.due_date] ||= []).push({ id: `s${s.id}`, title: s.title, grant: pl.grant.title, done: s.done });
      (m[pl.deadline] ||= []).push({ id: `d${pl.id}`, title: "Ariza muddati", grant: pl.grant.title, deadline: true });
    }
    return m;
  }, [me]);

  useEffect(() => {
    if (!open) return;
    const h = (e) => ref.current && !ref.current.contains(e.target) && setOpen(false);
    const k = (e) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", h);
    window.addEventListener("keydown", k);
    return () => { document.removeEventListener("mousedown", h); window.removeEventListener("keydown", k); };
  }, [open]);

  const toggle = () => {
    if (!open) { setView(new Date(now.getFullYear(), now.getMonth(), 1)); setSel(iso(now)); }
    setOpen((v) => !v);
  };

  const first = (view.getDay() + 6) % 7; // Monday-first grid
  const daysIn = new Date(view.getFullYear(), view.getMonth() + 1, 0).getDate();
  const cells = [...Array(first).fill(null), ...Array.from({ length: daysIn }, (_, i) => new Date(view.getFullYear(), view.getMonth(), i + 1))];
  const today = iso(now);
  const selDate = local(sel);
  const list = events[sel] || [];
  const upcoming = Object.keys(events).filter((d) => d >= today).sort().slice(0, 1)[0];

  return (
    <div className="cc" ref={ref}>
      <button className={`cc-btn ${open ? "on" : ""}`} onClick={toggle} aria-expanded={open} aria-label="Kalendar">
        <Icon name="calendar" size={18} />
        <span className="cc-date">{now.getDate()}-{MON_S[now.getMonth()]}, {WD[now.getDay()]}</span>
        <span className="cc-time">{pad(now.getHours())}:{pad(now.getMinutes())}<em>:{pad(now.getSeconds())}</em></span>
      </button>

      {open && (
        <div className="cc-pop">
          <div className="cc-head">
            <button className="icon-btn" onClick={() => setView(new Date(view.getFullYear(), view.getMonth() - 1, 1))} aria-label="Oldingi oy">
              <Icon name="arrow-right" size={16} className="flip" />
            </button>
            <b>{MONTHS[view.getMonth()]} {view.getFullYear()}</b>
            <button className="icon-btn" onClick={() => setView(new Date(view.getFullYear(), view.getMonth() + 1, 1))} aria-label="Keyingi oy">
              <Icon name="arrow-right" size={16} />
            </button>
          </div>
          <div className="cc-grid">
            {WD_S.map((d) => <span key={d} className="cc-wd">{d}</span>)}
            {cells.map((d, i) => {
              if (!d) return <span key={`e${i}`} />;
              const k = iso(d);
              const ev = events[k] || [];
              const hasDeadline = ev.some((e) => e.deadline);
              const pending = ev.filter((e) => !e.done).length;
              return (
                <button key={k} onClick={() => setSel(k)}
                  className={`cc-day ${k === today ? "today" : ""} ${k === sel ? "sel" : ""} ${k < today ? "past" : ""}`}>
                  {d.getDate()}
                  {ev.length > 0 && <i className={hasDeadline ? "red" : pending ? "blue" : "green"} />}
                </button>
              );
            })}
          </div>
          <div className="cc-list">
            <div className="cc-list-h">{selDate.getDate()}-{MON_S[selDate.getMonth()]}, {WD[selDate.getDay()]}</div>
            {list.length ? list.map((e) => (
              <Link key={e.id} to="/plans" onClick={() => setOpen(false)} className={`cc-ev ${e.deadline ? "dl" : ""} ${e.done ? "done" : ""}`}>
                <span className="cc-ev-dot" />
                <div><b>{e.title}</b><small>{e.grant}</small></div>
              </Link>
            )) : (
              <p className="cc-empty">
                Bu kunga vazifa yo'q.
                {upcoming && upcoming !== sel && (
                  <button className="linkish" onClick={() => { const d = local(upcoming); setView(new Date(d.getFullYear(), d.getMonth(), 1)); setSel(upcoming); }}>
                    Eng yaqin vazifa: {local(upcoming).getDate()}-{MON_S[local(upcoming).getMonth()]}
                  </button>
                )}
              </p>
            )}
            {!me?.plans.length && <p className="cc-empty">Grant sahifasida «Rejaga qo'shish»ni bosing — vazifalar shu yerda chiqadi.</p>}
          </div>
        </div>
      )}
    </div>
  );
}
