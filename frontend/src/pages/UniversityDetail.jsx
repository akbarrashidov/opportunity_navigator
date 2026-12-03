import { useParams } from "react-router-dom";
import { Flag, Icon } from "../components/Icons";
import { ErrorBox, FactList, GrantCard, RankBadge, Skeleton, useApi, useMeta } from "../components/ui";

const LEVEL_RE = [
  ["Bakalavr", /\b(BSc|BA|BEng|BBA|Bachelor|B\.|LLB|MBBS|bakalavr)/i],
  ["Magistratura", /\b(MSc|MA|MEng|MBA|Master|M\.|LLM|MPhil|magistr)/i],
  ["PhD", /\b(PhD|Doctor|DPhil|doktor)/i],
];

function groupPrograms(items) {
  const groups = { Bakalavr: [], Magistratura: [], PhD: [], Boshqa: [] };
  for (const it of items) {
    const g = LEVEL_RE.find(([, re]) => re.test(it))?.[0] || "Boshqa";
    groups[g].push(it);
  }
  return Object.entries(groups).filter(([, v]) => v.length);
}

export default function UniversityDetail() {
  const { id } = useParams();
  const meta = useMeta();
  const u = useApi(`universities/${id}/`);
  const facts = useApi(`universities/${id}/facts/`);
  const grants = useApi(`universities/${id}/grants/`);
  if (u.error) return <div className="page container"><ErrorBox error={u.error} /></div>;
  const d = u.data;
  const all = facts.data?.facts || [];
  const rankFact = all.find((f) => f.attribute === "world_ranking");
  const progFact = all.find((f) => f.attribute === "programs");
  const programs = (progFact?.value?.items || []).filter(Boolean);
  const fieldLabel = (k) => meta?.fields.find((x) => x.key === k)?.label || k;

  return (
    <div className="page">
      <div className="container detail">
        {!d ? <Skeleton h={90} n={1} cls="grid" /> : (
          <div className="dt-head">
            <div className="uni-title">
              <RankBadge rank={d.world_rank} big />
              <div>
                <h1><Flag iso2={d.country_iso2} size={22} /> {d.title}</h1>
                <p className="dt-sub">
                  {d.city_name && <><Icon name="pin" size={15} /> {d.city_name} · </>}
                  {d.world_rank
                    ? <>Dunyo reytingi: <b>{d.world_rank}-o'rin</b>{d.ranking_name ? ` (${d.ranking_name})` : ""}
                      {rankFact?.source_url && <a href={rankFact.source_url} target="_blank" rel="noopener noreferrer" className="src-mini">manba ↗</a>}</>
                    : "Dunyo reytingida ko'rsatilmagan"}
                </p>
              </div>
            </div>

            {d.fields?.length > 0 && (
              <div className="uni-block">
                <h3>Yo'nalishlar</h3>
                <div className="field-chips">{d.fields.map((k) => <span key={k}>{fieldLabel(k)}</span>)}</div>
              </div>
            )}

            {programs.length > 0 && (
              <div className="uni-block">
                <h3>Dasturlar</h3>
                <div className="prog-groups">
                  {groupPrograms(programs).map(([lvl, list]) => (
                    <div key={lvl} className="prog-group">
                      <b>{lvl}</b>
                      <ul>{list.map((p) => <li key={p}>{p}</li>)}</ul>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {d.website && (
              <div className="dt-actions">
                <a className="btn btn-ghost" href={d.website} target="_blank" rel="noopener noreferrer"><Icon name="external" size="sm" /> Rasmiy sayt</a>
              </div>
            )}
          </div>
        )}
        {facts.loading ? <Skeleton h={90} n={4} cls="grid" /> : facts.error ? <ErrorBox error={facts.error} /> : <FactList {...facts.data} />}
        {grants.data?.length > 0 && (
          <section className="section-block">
            <h2 className="sec" style={{ marginBottom: 14 }}>Universitet grantlari</h2>
            <div className="grid grid-2">{grants.data.map((g) => <GrantCard key={g.id} g={g} />)}</div>
          </section>
        )}
      </div>
    </div>
  );
}
