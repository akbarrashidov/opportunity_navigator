import QRCode from "qrcode";
import { useEffect, useRef, useState } from "react";
import { get, post, setSession } from "../api";
import { useAuth } from "../auth";
import { Icon } from "./Icons";

export function TelegramIcon({ size = 22 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true">
      <path fill="currentColor" d="M21.94 4.66 18.9 19.01c-.23 1.02-.83 1.27-1.69.79l-4.66-3.43-2.25 2.16c-.25.25-.46.46-.94.46l.33-4.74 8.63-7.8c.38-.33-.08-.52-.58-.19L7.07 13.03 2.48 11.6c-1-.31-1.02-1 .21-1.48L20.6 3.2c.83-.31 1.56.19 1.34 1.46Z" />
    </svg>
  );
}

export function LoginCard({ onDone, qr = false }) {
  const { refresh } = useAuth();
  const [link, setLink] = useState(null);
  const [qrUrl, setQrUrl] = useState("");
  const [status, setStatus] = useState("init"); // init | pending | ok | expired | error
  const [err, setErr] = useState("");
  const timer = useRef(null);

  const begin = async () => {
    setStatus("init");
    setErr("");
    try {
      const d = await post("auth/start/", {});
      setLink(d);
      setStatus("pending");
      if (qr) setQrUrl(await QRCode.toDataURL(d.bot_url, { margin: 1, width: 360, color: { dark: "#0b1a2e", light: "#ffffff" } }));
    } catch (e) {
      setErr(e.message);
      setStatus("error");
    }
  };

  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { begin(); return () => clearInterval(timer.current); }, []);

  useEffect(() => {
    clearInterval(timer.current);
    if (status !== "pending" || !link) return;
    timer.current = setInterval(async () => {
      try {
        const d = await get(`auth/poll/?token=${link.token}`, { fresh: true });
        if (d.status === "ok") {
          clearInterval(timer.current);
          setSession(d.session);
          setStatus("ok");
          await refresh();
          onDone && setTimeout(onDone, 800);
        } else if (d.status !== "pending") {
          clearInterval(timer.current);
          setStatus("expired");
        }
      } catch { /* keep polling */ }
    }, 2000);
    return () => clearInterval(timer.current);
  }, [status, link, refresh, onDone]);

  if (status === "ok") {
    return (
      <div className="lc lc-ok">
        <span className="lc-ok-ic"><Icon name="check" size={28} strokeWidth={2.5} /></span>
        <h2>Xush kelibsiz!</h2>
      </div>
    );
  }

  return (
    <div className="lc">
      <h2>Kirish</h2>
      <p className="lc-sub">Telegram orqali — parolsiz, 30 soniyada.</p>

      {status === "expired" ? (
        <button className="btn tg-btn" onClick={begin}><Icon name="refresh" size={18} /> Yangi havola</button>
      ) : (
        <a className={`btn tg-btn ${!link ? "disabled" : ""}`} href={link?.bot_url || "#"} target="_blank" rel="noopener noreferrer">
          <TelegramIcon size={20} /> Telegram orqali kirish
        </a>
      )}
      {status === "error" && <p className="lc-err">{err || "Xatolik. Qayta urinib ko'ring."}</p>}

      {qr && qrUrl && status === "pending" && (
        <div className="lc-qr">
          <div className="lc-or"><span>yoki telefon kamerasi bilan</span></div>
          <img src={qrUrl} alt="Telegram botga kirish QR kodi" width="168" height="168" />
        </div>
      )}

      {status === "pending" && <div className="lc-wait"><span className="pulse-dot" /> Botda tasdiqlash kutilmoqda</div>}
    </div>
  );
}

export default function LoginModal() {
  const { setLoginOpen } = useAuth();
  return (
    <div className="backdrop" onClick={() => setLoginOpen(false)}>
      <div className="modal login-modal" onClick={(e) => e.stopPropagation()}>
        <button className="icon-btn modal-x" onClick={() => setLoginOpen(false)} aria-label="Yopish"><Icon name="close" size={18} /></button>
        <LoginCard onDone={() => setLoginOpen(false)} />
      </div>
    </div>
  );
}
