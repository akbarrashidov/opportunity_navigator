import { useEffect, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../auth";
import ChatWidget from "./ChatWidget";
import ClockCalendar from "./ClockCalendar";
import { BrandMark, Icon } from "./Icons";
import LoginGate from "./LoginGate";
import ProfileModal from "./ProfileModal";

const NAV = [
  ["/", "home", "Bosh panel", true],
  ["/grants", "award", "Grantlar"],
  ["/universities", "cap", "Universitetlar"],
  ["/countries", "globe", "Davlatlar"],
  ["/plans", "calendar", "Mening rejam"],
];

export default function Layout() {
  const { me, ready, logout } = useAuth();
  const [profileOpen, setProfileOpen] = useState(false);
  const [drawer, setDrawer] = useState(false);
  const [q, setQ] = useState("");
  const loc = useLocation();
  const nav = useNavigate();

  useEffect(() => { setDrawer(false); window.scrollTo(0, 0); }, [loc.pathname]);
  useEffect(() => {
    const o = () => setProfileOpen(true);
    window.addEventListener("open-profile", o);
    return () => window.removeEventListener("open-profile", o);
  }, []);

  if (!ready) return <div className="splash"><BrandMark size={52} /></div>;
  if (!me) return <LoginGate />;

  const name = me.profile.full_name || me.profile.username || "Talaba";
  const initials = name.split(/\s+/).map((w) => w[0]).slice(0, 2).join("").toUpperCase();
  const search = (e) => {
    e.preventDefault();
    if (q.trim()) nav(`/grants?q=${encodeURIComponent(q.trim())}`);
    setQ("");
  };

  return (
    <div className="shell">
      <aside className={`sidebar ${drawer ? "open" : ""}`}>
        <Link to="/" className="brand sb-brand"><BrandMark size={34} /><span>Opportunity <span>Navigator</span></span></Link>
        <nav className="sb-nav" aria-label="Platforma">
          {NAV.map(([to, icon, label, end]) => (
            <NavLink key={to} to={to} end={end}>
              <Icon name={icon} size={19} /> <span>{label}</span>
              {to === "/plans" && me.plans.length > 0 && <em className="sb-badge">{me.plans.length}</em>}
            </NavLink>
          ))}
        </nav>
        <div className="sb-foot">
          <button className="sb-profile" onClick={() => setProfileOpen(true)}>
            <span className="avatar">{initials}</span>
            <div className="sb-user-txt"><b>{name}</b><small>🪙 {me.profile.coins} coin · profil</small></div>
            <Icon name="arrow-right" size={15} />
          </button>
        </div>
      </aside>
      {drawer && <div className="sb-scrim" onClick={() => setDrawer(false)} />}

      <div className="main">
        <header className="topbar">
          <button className="icon-btn tb-menu" onClick={() => setDrawer(true)} aria-label="Menyu"><Icon name="menu" size={20} /></button>
          <Link to="/" className="brand tb-brand"><BrandMark size={30} /></Link>
          <form className="tb-search" onSubmit={search}>
            <Icon name="search" size={17} />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Grant qidirish…" aria-label="Grant qidirish" />
            <kbd>Enter</kbd>
          </form>
          <div className="tb-actions">
            <ClockCalendar />
          </div>
        </header>
        <main className="content">
          <Outlet />
        </main>
      </div>

      <nav className="tabbar" aria-label="Asosiy bo'limlar">
        {NAV.map(([to, icon, label, end]) => (
          <NavLink key={to} to={to} end={end}><Icon name={icon} size={20} /><span>{label === "Mening rejam" ? "Reja" : label === "Universitetlar" ? "Univer" : label.split(" ")[0]}</span></NavLink>
        ))}
      </nav>

      <ChatWidget />
      {profileOpen && <ProfileModal onClose={() => setProfileOpen(false)} />}
    </div>
  );
}
