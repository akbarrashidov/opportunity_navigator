import { useEffect, useState } from "react";
import ChatPanel from "./ChatPanel";
import { Icon } from "./Icons";

// Floating AI assistant: launcher button bottom-right, panel slides up (full-screen sheet on phones).
// Open from anywhere: window.dispatchEvent(new CustomEvent("open-chat", { detail: { q } }))
export default function ChatWidget() {
  const [open, setOpen] = useState(false);
  const [initial, setInitial] = useState(null);

  useEffect(() => {
    const h = (e) => {
      setOpen(true);
      if (e.detail?.q) setInitial({ q: e.detail.q, fresh: e.detail.fresh ?? false, t: Date.now() });
    };
    window.addEventListener("open-chat", h);
    return () => window.removeEventListener("open-chat", h);
  }, []);
  useEffect(() => {
    const k = (e) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, []);
  return (
    <>
      <div className={`cw-panel ${open ? "open" : ""}`} role="dialog" aria-label="AI yordamchi" aria-hidden={!open}>
        {open && (
          <ChatPanel
            compact
            initial={initial}
            onInitialDone={() => setInitial(null)}
            header={({ reset, empty }) => (
              <div className="cw-head">
                <span className="ai-orb sm"><Icon name="sparkle" size={16} /></span>
                <div className="cw-title"><b>AI yordamchi</b><small><i /> Bazadagi faktlar asosida</small></div>
                {!empty && <button className="icon-btn" onClick={reset} title="Yangi suhbat" aria-label="Yangi suhbat"><Icon name="refresh" size={17} /></button>}
                <button className="icon-btn" onClick={() => setOpen(false)} title="Yopish" aria-label="Yopish"><Icon name="close" size={18} /></button>
              </div>
            )}
          />
        )}
      </div>
      <button className={`cw-fab ${open ? "hidden" : ""}`} onClick={() => setOpen(true)} aria-label="AI yordamchini ochish">
        <Icon name="sparkle" size={20} />
        <span>AI yordamchi</span>
      </button>
    </>
  );
}
