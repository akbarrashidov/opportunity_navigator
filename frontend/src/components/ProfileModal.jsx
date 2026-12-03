import { useState } from "react";
import { loadProfile, saveProfile } from "../api";
import { useAuth } from "../auth";
import { Icon } from "./Icons";
import { flag, useApi, useMeta } from "./ui";

export default function ProfileModal({ onClose }) {
  const meta = useMeta();
  const { me, refresh, logout } = useAuth();
  const countries = useApi("countries/").data || [];
  const [p, setP] = useState(loadProfile() || { level: "", field: "", gpa: "", ielts: "", budget_usd_month: "", countries: [] });
  const set = (k) => (e) => setP({ ...p, [k]: e.target.value });
  const toggle = (iso) =>
    setP({ ...p, countries: p.countries.includes(iso) ? p.countries.filter((c) => c !== iso) : [...p.countries, iso] });

  const submit = (e) => {
    e.preventDefault();
    saveProfile(p);
    if (me) setTimeout(refresh, 400);
    onClose();
  };

  return (
    <div className="backdrop" onClick={onClose}>
      <form className="modal" onClick={(e) => e.stopPropagation()} onSubmit={submit}>
        <button type="button" className="icon-btn modal-x" onClick={onClose} aria-label="Yopish"><Icon name="close" size={18} /></button>
        <h2>Profil</h2>
        <div className="form-grid">
          <div className="field">
            <label>O'qish darajasi</label>
            <select className="select" value={p.level} onChange={set("level")}>
              <option value="">Tanlanmagan</option>
              {meta?.levels.map((l) => <option key={l.key} value={l.key}>{l.label}</option>)}
            </select>
          </div>
          <div className="field">
            <label>Yo'nalish</label>
            <select className="select" value={p.field} onChange={set("field")}>
              <option value="">Tanlanmagan</option>
              {meta?.fields.map((f) => <option key={f.key} value={f.key}>{f.label}</option>)}
            </select>
          </div>
          <div className="field">
            <label>GPA (5 ballik)</label>
            <input className="input" type="number" step="0.01" min="0" max="5" placeholder="masalan 4.5" value={p.gpa} onChange={set("gpa")} />
          </div>
          <div className="field">
            <label>IELTS</label>
            <input className="input" type="number" step="0.5" min="0" max="9" placeholder="masalan 6.5" value={p.ielts} onChange={set("ielts")} />
          </div>
          <div className="field full">
            <label>Oylik yashash byudjeti (USD)</label>
            <input className="input" type="number" min="0" placeholder="masalan 600" value={p.budget_usd_month} onChange={set("budget_usd_month")} />
          </div>
          <div className="field full">
            <label>Qiziqtirgan davlatlar (bo'sh = hammasi)</label>
            <div className="pick">
              {countries.map((c) => (
                <button type="button" key={c.iso2} className={p.countries.includes(c.iso2) ? "on" : ""} onClick={() => toggle(c.iso2)}>
                  <span>{flag(c.iso2)}</span> {c.name_uz}
                </button>
              ))}
            </div>
          </div>
        </div>
        <div className="modal-actions">
          {me && <button type="button" className="linkish small" style={{ marginRight: "auto", color: "var(--muted-2)" }} onClick={() => { onClose(); logout(); }}>Akkauntdan chiqish</button>}
          {!me && loadProfile() && (
            <button type="button" className="btn btn-ghost" onClick={() => { localStorage.removeItem("on_profile_v1"); saveProfile(null); onClose(); }}>
              Profilni o'chirish
            </button>
          )}
          <button type="button" className="btn btn-ghost" onClick={onClose}>Bekor qilish</button>
          <button className="btn btn-primary"><Icon name="check" size="sm" /> Saqlash</button>
        </div>
      </form>
    </div>
  );
}
