import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { get } from "../api";
import { Flag, Icon } from "./Icons";

export const BOT_URL = "https://t.me/opportunitynavigatorbot";

export function flag(iso2, size = 16) {
  return <Flag iso2={iso2} size={size} />;
}

export function askAI(q) {
  window.dispatchEvent(new CustomEvent("open-chat", { detail: { q, fresh: true } }));
}

export function useApi(path, deps = []) {
  const [state, setState] = useState({ data: null, loading: true, error: null });
  useEffect(() => {
    if (!path) return;
    let alive = true;
    setState((s) => ({ ...s, loading: true, error: null }));
    get(path)
      .then((data) => alive && setState({ data, loading: false, error: null }))
      .catch((error) => alive && setState({ data: null, loading: false, error }));
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, ...deps]);
  return state;
}

export function useMeta() {
  return useApi("meta/").data;
}

const MONTHS = ["yan", "fev", "mar", "apr", "may", "iyn", "iyl", "avg", "sen", "okt", "noy", "dek"];
export function fmtDate(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return `${d.getDate()}-${MONTHS[d.getMonth()]} ${d.getFullYear()}`;
}

export function daysLeft(iso) {
  if (!iso) return null;
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return Math.round((new Date(iso) - today) / 86400000);
}

export function Deadline({ date }) {
  const n = daysLeft(date);
  if (n === null) return <span className="deadline unk"><Icon name="clock" size="sm" /> Muddat e'lon qilinmagan</span>;
  if (n < 0) return <span className="deadline unk"><Icon name="clock" size="sm" /> {fmtDate(date)} · o'tgan</span>;
  return (
    <span className={`deadline ${n <= 30 ? "soon" : "ok"}`}>
      <Icon name="calendar" size="sm" /> {fmtDate(date)} · {n === 0 ? "bugun" : `${n} kun`}
    </span>
  );
}

export const COVERAGE = { full: ["To'liq grant", ""], partial: ["Qisman grant", "blue"], tuition: ["O'qish puli", "blue"] };
export const LEVELS = { bachelor: "Bakalavr", master: "Magistr", phd: "PhD", short: "Qisqa muddat" };

export function CoverageTag({ value }) {
  if (!value) return null;
  const [label, cls] = COVERAGE[value] || [value, "gray"];
  return <span className={`tag ${cls}`}>{label}</span>;
}

export function RankBadge({ rank, big = false }) {
  if (!rank) return <span className={`rank none ${big ? "big" : ""}`}>—</span>;
  return <span className={`rank ${rank <= 100 ? "top" : rank <= 500 ? "mid" : ""} ${big ? "big" : ""}`} title="Dunyo reytingi">#{rank}</span>;
}

export function GrantCard({ g }) {
  const amount = g.highlights?.amount?.text;
  const n = daysLeft(g.next_deadline);
  const m = g.match;
  return (
    <Link to={`/grants/${g.id}`} className="card hover-lift g-card">
      <div className="g-top">
        <span className="g-country"><Flag iso2={g.country_iso2} size={14} /> {g.country_name}</span>
        {m ? <span className={`fit ${m.score >= 75 ? "hi" : m.score >= 55 ? "mid" : ""}`}>{m.score}% mos</span> : <CoverageTag value={g.coverage} />}
      </div>
      <h3>{g.title}</h3>
      {g.university_name && <div className="g-uni"><Icon name="building" size="sm" /> {g.university_name}</div>}
      <div className="g-chips">
        {(g.levels || []).map((l) => <span key={l} className="chip">{LEVELS[l] || l}</span>)}
        {g.min_ielts && <span className="chip">IELTS {Number(g.min_ielts)}+</span>}
      </div>
      {m?.reasons?.length > 0 && (
        <ul className="g-why">{m.reasons.slice(0, 3).map((r) => <li key={r}><Icon name="check" size={13} strokeWidth={2.4} /> {r}</li>)}
          {m.warnings?.slice(0, 1).map((w) => <li key={w} className="warn"><Icon name="info" size={13} /> {w}</li>)}</ul>
      )}
      {amount && !m && <div className="g-amount"><Icon name="coins" size="sm" /><span>{amount}</span></div>}
      <div className="g-foot">
        <Deadline date={g.next_deadline} />
        {n !== null && n >= 0 && n <= 30 && <span className="tag red">Muddat yaqin</span>}
        <span className="g-go" aria-hidden="true"><Icon name="arrow-right" size="sm" /></span>
      </div>
    </Link>
  );
}

export function Skeleton({ h = 120, n = 6, cls = "grid grid-3" }) {
  return (
    <div className={cls}>
      {Array.from({ length: n }).map((_, i) => <div key={i} className="skel" style={{ height: h }} />)}
    </div>
  );
}

export function ErrorBox({ error }) {
  return <div className="card empty">Ma'lumotni yuklab bo'lmadi ({String(error?.message || error)}). Sahifani yangilab ko'ring.</div>;
}

function host(url) {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

const FACT_ICONS = {
  tuition: "coins", tuition_range: "coins", amount: "coins", dorm_cost: "building", rent_monthly: "building",
  food_monthly: "wallet", transport_monthly: "wallet", monthly_cost_total: "wallet", hidden_costs: "wallet", part_time_wage: "coins",
  student_work_hours: "briefcase", graduate_job_market: "briefcase", post_study_work_visa: "landmark", residence_path: "landmark",
  visa_requirements_uz: "landmark", visa_refusal_reasons: "landmark", safety: "shield", healthcare_students: "shield",
  deadline: "calendar", application_deadlines: "calendar", official_website: "external", official_url: "external",
  open_to_uzbek: "verified", coverage: "award", eligible_levels: "cap", eligible_fields: "cap", programs: "cap",
  admission_requirements: "check", required_documents: "check", min_ielts: "check", min_gpa: "check",
  language_requirements: "chat", uzbek_community: "pin", provider: "landmark", top_universities_by_field: "cap",
  country_scholarships: "award", university_scholarships: "award", research_strengths: "sparkle", selection_process: "check",
};

const HIDDEN = new Set(["official_website", "official_url", "provider", "world_ranking", "fields_offered", "programs"]); // shown in headers

export function FactList({ facts }) {
  const list = (facts || []).filter((f) => !HIDDEN.has(f.attribute));
  if (!list.length) return <div className="card empty">Ma'lumot hali yo'q.</div>;
  return (
    <div className="card facts">
      {list.map((f) => (
        <div className="fact" key={f.id}>
          <h4><span className="fact-ic"><Icon name={FACT_ICONS[f.attribute] || "info"} size={15} /></span>{f.label}</h4>
          <p>{f.value_uz}</p>
          {f.source_url && (
            <a className="fact-link" href={f.source_url} target="_blank" rel="noopener noreferrer">
              <Icon name="external" size={13} /> {host(f.source_url)}
            </a>
          )}
        </div>
      ))}
    </div>
  );
}

export function Pager({ count, limit, offset, onChange }) {
  if (!count || count <= limit) return null;
  const page = Math.floor(offset / limit) + 1;
  const pages = Math.ceil(count / limit);
  return (
    <div className="pager">
      <button className="btn btn-ghost btn-sm" disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))}>← Oldingi</button>
      <span className="count" style={{ alignSelf: "center" }}>{page} / {pages}</span>
      <button className="btn btn-ghost btn-sm" disabled={offset + limit >= count} onClick={() => onChange(offset + limit)}>Keyingi →</button>
    </div>
  );
}
