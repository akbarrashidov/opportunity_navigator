import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { get, getSession, post, saveProfile, setSession } from "./api";

const Ctx = createContext(null);
export const useAuth = () => useContext(Ctx);

export function AuthProvider({ children }) {
  const [me, setMe] = useState(null); // {profile, plans}
  const [ready, setReady] = useState(!getSession());
  const [loginOpen, setLoginOpen] = useState(false);

  const refresh = useCallback(async () => {
    if (!getSession()) { setMe(null); setReady(true); return null; }
    try {
      const d = await get("me/", { fresh: true });
      setMe(d);
      saveProfile(d.profile, { sync: false }); // local copy drives matching + the chat agent
      return d;
    } catch {
      setSession("");
      setMe(null);
      return null;
    } finally {
      setReady(true);
    }
  }, []);

  useEffect(() => { refresh(); }, [refresh]);
  useEffect(() => {
    const o = () => setLoginOpen(true);
    window.addEventListener("open-login", o);
    return () => window.removeEventListener("open-login", o);
  }, []);

  const logout = async () => {
    await post("auth/logout/", {}).catch(() => {});
    setSession("");
    setMe(null);
    saveProfile(null, { sync: false }); // don't leave personal data in this browser
  };
  const setPlans = (plans) => setMe((m) => (m ? { ...m, plans } : m));

  return (
    <Ctx.Provider value={{ me, ready, refresh, logout, setPlans, loginOpen, setLoginOpen, openLogin: () => setLoginOpen(true) }}>
      {children}
    </Ctx.Provider>
  );
}
