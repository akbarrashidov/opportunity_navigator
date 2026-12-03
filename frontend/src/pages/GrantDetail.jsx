import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { post } from "../api";
import { useAuth } from "../auth";
import { Flag, Icon } from "../components/Icons";
import { COVERAGE, Deadline, ErrorBox, FactList, LEVELS, Skeleton, useApi } from "../components/ui";

export default function GrantDetail() {
  const { id } = useParams();
  const g = useApi(`grants/${id}/`);
  const facts = useApi(`grants/${id}/facts/`);
  const { me, setPlans } = useAuth();
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  if (g.error) return <div className="page container"><ErrorBox error={g.error} /></div>;
  const d = g.data;
  const inPlan = me?.plans.some((p) => String(p.grant.id) === String(id));

  const addPlan = async () => {
    setBusy(true);
    setMsg("");
    try {
      setPlans((await post("me/plans/", { grant: Number(id) })).plans);
      setMsg("Reja tayyor");
    } catch (e) {
      setMsg(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="page">
      <div className="container detail">
        {!d ? <Skeleton h={120} n={1} cls="grid" /> : (
          <div className="dt-head">
            <h1><Flag iso2={d.country_iso2} size={22} /> {d.title}</h1>
            <div className="dt-facts">
              <div><span>Muddat</span><Deadline date={d.next_deadline} /></div>
              <div><span>Qoplash</span><b>{COVERAGE[d.coverage]?.[0] || "—"}</b></div>
              <div><span>Daraja</span><b>{d.levels?.length ? d.levels.map((l) => LEVELS[l] || l).join(", ") : "—"}</b></div>
              <div><span>IELTS</span><b>{d.min_ielts ? `${Number(d.min_ielts)}+` : "—"}</b></div>
            </div>
            <div className="dt-actions">
              {inPlan
                ? <Link className="btn btn-soft" to="/plans"><Icon name="check" size="sm" /> Rejada bor</Link>
                : <button className="btn btn-primary" onClick={addPlan} disabled={busy}>
                    {busy ? <><span className="spin" /> AI reja tuzmoqda…</> : <><Icon name="calendar" size="sm" /> Rejaga qo'shish</>}
                  </button>}
              {d.website && <a className="btn btn-ghost" href={d.website} target="_blank" rel="noopener noreferrer"><Icon name="external" size="sm" /> Rasmiy sahifa</a>}
              {msg && (msg === "Reja tayyor" ? <Link to="/plans" className="dt-msg">✓ Reja tayyor — ko'rish →</Link> : <span className="dt-msg err">{msg}</span>)}
            </div>
          </div>
        )}
        {facts.loading ? <Skeleton h={90} n={4} cls="grid" /> : facts.error ? <ErrorBox error={facts.error} /> : <FactList {...facts.data} />}
      </div>
    </div>
  );
}
