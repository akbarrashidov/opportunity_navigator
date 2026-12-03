import { useId } from "react";
// Icons: Lucide (consistent 24px line set). Flags: flag-icons SVGs (emoji flags render as letters on Windows).
import {
  ArrowRight, ArrowUpRight, Award, BadgeCheck, Bot, Briefcase, Building2, CalendarClock, Check, ChevronDown, Clock,
  Coins, ExternalLink, Filter, Globe, GraduationCap, House, Info, Landmark, MapPin, Maximize2, Menu, MessageCircle,
  RotateCcw, Scale, Search, Send, ShieldCheck, SlidersHorizontal, Sparkles, UserRound, Wallet, X,
} from "lucide-react";

const MAP = {
  "arrow-right": ArrowRight, "arrow-up-right": ArrowUpRight, target: Award, award: Award, verified: BadgeCheck,
  bot: Bot, briefcase: Briefcase, building: Building2, calendar: CalendarClock, check: Check, "chevron-down": ChevronDown,
  clock: Clock, coins: Coins, external: ExternalLink, filter: SlidersHorizontal, funnel: Filter, globe: Globe,
  cap: GraduationCap, home: House, info: Info, landmark: Landmark, pin: MapPin, expand: Maximize2, menu: Menu,
  chat: MessageCircle, refresh: RotateCcw, compare: Scale, search: Search, send: Send, shield: ShieldCheck,
  sparkle: Sparkles, user: UserRound, wallet: Wallet, close: X,
};

export function Icon({ name, size, className = "", strokeWidth = 1.9 }) {
  const C = MAP[name] || Info;
  const px = size === "sm" ? 16 : size === "lg" ? 26 : typeof size === "number" ? size : 20;
  return <C className={`ic ${className}`} width={px} height={px} style={{ width: px, height: px, flex: "0 0 auto" }} strokeWidth={strokeWidth} aria-hidden="true" />;
}

const FLAGS = import.meta.glob("/node_modules/flag-icons/flags/4x3/*.svg", { eager: true, query: "?url", import: "default" });

export function Flag({ iso2, size = 20, className = "" }) {
  const src = iso2 && FLAGS[`/node_modules/flag-icons/flags/4x3/${iso2.toLowerCase()}.svg`];
  if (!src) return <span className={`flag-img flag-none ${className}`} style={{ width: size * 1.333, height: size }}><Globe width={size * 0.8} height={size * 0.8} /></span>;
  return <img className={`flag-img ${className}`} src={src} alt="" width={Math.round(size * 1.333)} height={size} loading="lazy" />;
}

export function BrandMark({ size = 36 }) {
  const id = `bm${useId().replace(/:/g, "")}`;
  return (
    <svg className="brand-mark" width={size} height={size} viewBox="0 0 48 48" fill="none" aria-hidden="true">
      <defs><linearGradient id={id} x1="6" y1="6" x2="42" y2="42"><stop stopColor="#2f86ff" /><stop offset="1" stopColor="#0ea5c9" /></linearGradient></defs>
      <rect x="2" y="2" width="44" height="44" rx="13" fill={`url(#${id})`} />
      <circle cx="24" cy="24" r="12.5" stroke="#fff" strokeOpacity=".55" strokeWidth="2" />
      <path d="M30.4 17.6 26.3 26.3l-8.7 4.1 4.1-8.7 8.7-4.1Z" fill="#fff" />
      <circle cx="24" cy="24" r="1.8" fill="#1d6fe0" />
    </svg>
  );
}
