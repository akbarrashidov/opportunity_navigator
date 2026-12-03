import { Link } from "react-router-dom";
import { Icon } from "../components/Icons";
import { ErrorBox, Skeleton, flag, useApi } from "../components/ui";

export default function Countries() {
  const { data, loading, error } = useApi("countries/");
  return (
    <div className="page">
      <div className="container">
        <div className="phead">
          <div>
            <h1>Davlatlar</h1>
          </div>
        </div>
        {error ? <ErrorBox error={error} /> : loading ? <Skeleton h={170} /> : (
          <div className="grid grid-3">
            {data.map((c) => (
              <Link key={c.id} to={`/countries/${c.id}`} className="card hover-lift c-card">
                <div className="c-top">
                  <span className="flag-lg">{flag(c.iso2, 30)}</span>
                  <div><h3>{c.name_uz}</h3><small>{c.name}</small></div>
                </div>
                <div className="c-nums">
                  <div><b>{c.monthly_cost_usd ? `$${Math.round(c.monthly_cost_usd).toLocaleString("ru-RU")}` : "—"}</b><span>oyiga xarajat</span></div>
                  <div><b>{c.universities_count}</b><span>universitet</span></div>
                  <div><b>{c.grants_count}</b><span>grant</span></div>
                </div>
              </Link>
            ))}
          </div>
        )}
        <p className="muted small" style={{ marginTop: 16 }}>
          Oylik xarajat — viza/immigratsiya idorasi talab qiladigan yoki rasmiy manbada ko'rsatilgan yuqori chegaradan AQSh dollariga taxminiy hisoblangan.
        </p>
      </div>
    </div>
  );
}
