import { useEffect, useRef, useState } from "react";
import { loadProfile, post } from "../api";
import { Icon } from "./Icons";

const SKEY = "on_chat_v2";
const SUGGEST = [
  "To'liq qoplanadigan magistratura grantlari qaysi davlatlarda ko'p?",
  "IELTS 6.0 bilan qaysi grantlarga topshirsa bo'ladi?",
  "Germaniya va Koreyada yashash xarajatini solishtir",
  "Stipendium Hungaricum: muddat va talablar",
];

function load() {
  try {
    return JSON.parse(sessionStorage.getItem(SKEY)) || { session: "", messages: [] };
  } catch {
    return { session: "", messages: [] };
  }
}

const host = (u) => { try { return new URL(u).hostname.replace(/^www\./, ""); } catch { return "manba"; } };

// Safe renderer for the agent's answer: paragraphs, "- " lists, **bold**, [F123] / [F1, F2] citations.
function Inline({ text, facts }) {
  return text.split(/(\*\*[^*]+\*\*|\[F\d+(?:,\s*F?\d+)*\])/g).map((p, i) => {
    if (p.startsWith("**") && p.endsWith("**")) return <b key={i}>{p.slice(2, -2)}</b>;
    const m = p.match(/^\[F(.+)\]$/);
    if (m) {
      return m[1].split(/,\s*F?/).map((id) => {
        const n = facts.findIndex((f) => String(f.id) === id.trim());
        return n >= 0
          ? <a key={i + id} className="cite" href={facts[n].source_url} target="_blank" rel="noopener noreferrer" title={`${facts[n].entity} · ${facts[n].label}`}>{n + 1}</a>
          : null;
      });
    }
    return <span key={i}>{p}</span>;
  });
}

function Answer({ text, facts }) {
  const blocks = [];
  let list = null;
  text.split("\n").forEach((line) => {
    const t = line.trim();
    if (/^[-*•]\s+/.test(t) || /^\d+[.)]\s+/.test(t)) {
      if (!list) blocks.push((list = { list: [] }));
      list.list.push(t.replace(/^([-*•]|\d+[.)])\s+/, ""));
    } else {
      list = null;
      if (t) blocks.push({ p: t.replace(/^#+\s*/, ""), head: /^#+\s/.test(t) });
    }
  });
  return (
    <>
      {blocks.map((b, i) => b.list
        ? <ul key={i}>{b.list.map((li, j) => <li key={j}><Inline text={li} facts={facts} /></li>)}</ul>
        : <p key={i} className={b.head ? "h" : ""}><Inline text={b.p} facts={facts} /></p>)}
      {facts.length > 0 && (
        <details className="srcs">
          <summary><Icon name="verified" size="sm" /> {facts.length} ta manba</summary>
          <ol>
            {facts.map((f) => (
              <li key={f.id}>
                <span>{f.entity} · {f.label}</span>{" "}
                <a href={f.source_url} target="_blank" rel="noopener noreferrer">{host(f.source_url)}</a>
                {f.status === "pending" && <em> · tekshiruvda</em>}
              </li>
            ))}
          </ol>
        </details>
      )}
    </>
  );
}

function BuyLimit({ info }) {
  const [res, setRes] = useState("");
  const buy = async () => {
    try {
      setRes((await post("me/buy-limit/", {})).message);
    } catch (e) {
      setRes(e.message);
    }
  };
  return (
    <div className="buy-limit">
      <span>Sizda {info.coins} 🪙. Coin rejadagi vazifalarni bajarib yig'iladi.</span>
      {res ? <b>{res}</b> : <button className="btn btn-primary btn-sm" onClick={buy}>{info.price} 🪙 → +1 kunlik limit</button>}
    </div>
  );
}

export default function ChatPanel({ compact = false, initial, onInitialDone, header }) {
  const [st, setSt] = useState(load);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [left, setLeft] = useState(null);
  const scroller = useRef(null);
  const input = useRef(null);

  useEffect(() => {
    try { sessionStorage.setItem(SKEY, JSON.stringify(st)); } catch { /* ignore */ }
    const el = scroller.current;
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
  }, [st, busy]);

  useEffect(() => { input.current?.focus(); }, []);

  const send = async (msg, fresh = false) => {
    msg = (msg || "").trim();
    if (!msg || busy) return;
    const base = fresh ? { session: "", messages: [] } : st;
    setSt({ ...base, messages: [...base.messages, { role: "user", text: msg }] });
    setText("");
    setBusy(true);
    try {
      const d = await post("chat/", { message: msg, session: base.session, profile: loadProfile(), reset: fresh || !base.session });
      setSt((s) => ({ session: d.session, messages: [...s.messages, { role: "bot", text: d.answer, facts: d.facts }] }));
      if (typeof d.limit_left === "number") setLeft(d.limit_left);
    } catch (e) {
      setSt((s) => ({ ...s, messages: [...s.messages, { role: "err", text: e.message || "Xatolik yuz berdi.", limit: e.data?.limit ? e.data : null }] }));
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    if (initial) {
      send(initial.q, initial.fresh);
      onInitialDone?.();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initial]);

  const reset = () => setSt({ session: "", messages: [] });
  const empty = st.messages.length === 0;

  return (
    <div className={`chatp ${compact ? "compact" : ""}`}>
      {header?.({ reset, empty })}
      <div className="chatp-scroll" ref={scroller}>
        {empty ? (
          <div className="chatp-empty">
            <span className="ai-orb"><Icon name="sparkle" size={compact ? 22 : 26} /></span>
            <h3>Qanday yordam bera olaman?</h3>
            <p>Grantlar, universitetlar va davlatlar bo'yicha so'rang.</p>
            <div className="suggest">
              {SUGGEST.map((s) => <button key={s} onClick={() => send(s, true)}><Icon name="arrow-up-right" size="sm" /> {s}</button>)}
            </div>
          </div>
        ) : st.messages.map((m, i) => (
          <div key={i} className={`msg ${m.role === "user" ? "user" : m.role === "err" ? "bot err" : "bot"}`}>
            {m.role === "bot" ? <Answer text={m.text} facts={m.facts || []} /> : m.text}
            {m.limit && <BuyLimit info={m.limit} />}
          </div>
        ))}
        {busy && <div className="msg bot thinking"><span className="typing"><i /><i /><i /></span> Bazadan qidirilmoqda…</div>}
      </div>
      {left !== null && left < 0.15 && <div className="chat-left">Bugungi limitingiz deyarli tugadi</div>}
      <form className="composer" onSubmit={(e) => { e.preventDefault(); send(text); }}>
        <textarea ref={input} rows={1} value={text} placeholder="Savolingizni yozing…" onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(text); } }} />
        <button className="send-btn" disabled={busy || !text.trim()} aria-label="Yuborish"><Icon name="send" size={18} /></button>
      </form>
    </div>
  );
}
