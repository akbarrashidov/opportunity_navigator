import { BrandMark, Icon } from "./Icons";
import { LoginCard, TelegramIcon } from "./LoginModal";

const PERKS = [
  ["award", "Sizga mos grantlar"],
  ["sparkle", "Shaxsiy AI yordamchi"],
  ["calendar", "Reja va eslatmalar"],
];

// Animated phone: what registration in the Telegram bot looks like.
function PhoneDemo() {
  return (
    <div className="pd" aria-hidden="true">
      <div className="pd-phone">
        <div className="pd-notch" />
        <div className="pd-head">
          <span className="pd-ava"><BrandMark size={30} /></span>
          <div><b>Opportunity Navigator</b><small>bot</small></div>
        </div>
        <div className="pd-chat">
          <div className="pd-msg bot" style={{ "--d": ".3s" }}>Assalomu alaykum! Ro'yxatdan o'tish uchun raqamingizni yuboring.</div>
          <div className="pd-msg me contact" style={{ "--d": "1.3s" }}>
            <span className="pd-contact-ic"><Icon name="user" size={16} /></span>
            <div><b>Telefon raqam</b><small>+998 •• ••• •• ••</small></div>
          </div>
          <div className="pd-msg bot" style={{ "--d": "2.3s" }}>Qaysi darajada o'qimoqchisiz?
            <div className="pd-btns"><span>Bakalavr</span><span className="on">Magistratura</span></div>
          </div>
          <div className="pd-msg bot ok" style={{ "--d": "3.4s" }}>
            <Icon name="check" size={16} strokeWidth={2.6} /> Saytga kirish tasdiqlandi
          </div>
        </div>
        <div className="pd-input"><span>Xabar</span><TelegramIcon size={18} /></div>
      </div>
      <div className="pd-float f1" style={{ "--d": "2.8s" }}><span className="pdf-ic g"><Icon name="award" size={16} /></span><div><b>13 ta grant</b><small>sizga mos</small></div></div>
      <div className="pd-float f2" style={{ "--d": "3.8s" }}><span className="pdf-ic b"><Icon name="calendar" size={16} /></span><div><b>15-yanvar</b><small>muddat eslatmasi</small></div></div>
    </div>
  );
}

export default function LoginGate() {
  return (
    <div className="gate2">
      <section className="g2-art">
        <a href="/" className="g2-brand"><BrandMark size={36} /><span>Opportunity <b>Navigator</b></span></a>
        <div className="g2-copy">
          <h1>Grantingiz sari <span>shaxsiy yo'l</span></h1>
          <ul className="g2-perks">
            {PERKS.map(([ic, t]) => <li key={t}><Icon name={ic} size={18} /> {t}</li>)}
          </ul>
        </div>
        <PhoneDemo />
      </section>
      <section className="g2-form">
        <div className="g2-top-m">
          <a href="/" className="g2-brand"><BrandMark size={34} /><span>Opportunity <b>Navigator</b></span></a>
          <h1>Grantingiz sari <span>shaxsiy yo'l</span></h1>
        </div>
        <div className="g2-card"><LoginCard qr /></div>
        <ul className="g2-perks-m">
          {PERKS.map(([ic, t]) => <li key={t}><Icon name={ic} size={17} /> {t}</li>)}
        </ul>
        <a href="/" className="g2-back"><Icon name="arrow-right" size={15} className="flip" /> Bosh sahifa</a>
      </section>
    </div>
  );
}
