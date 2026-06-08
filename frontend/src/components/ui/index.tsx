// Shared UI primitives — import from here, not from Chat.tsx

import { useState } from "react";

const T = {
  accent:     "#5b5bd6",
  accentLt:   "#818cf8",
  accentGlow: "rgba(91,91,214,0.14)",
  text:       "#e2e8f0",
  textSec:    "#8892a4",
  textMuted:  "#3d4a5c",
  success:    "#34d399",
  border:     "rgba(255,255,255,0.06)",
  elevated:   "#111827",
  surface:    "#0b0f18",
};

export { T };

// ── Avatar ────────────────────────────────────────────────────────────────
export function Avatar({ size = 22, children }: { size?: number; children: React.ReactNode }) {
  return (
    <div style={{
      width: size, height: size, borderRadius: "50%", flexShrink: 0,
      background: `linear-gradient(135deg, ${T.accent}, ${T.accentLt})`,
      display: "flex", alignItems: "center", justifyContent: "center",
      fontSize: size * 0.4, fontWeight: 700, color: "#fff",
    }}>{children}</div>
  );
}

// ── Generic button ─────────────────────────────────────────────────────────
interface BtnProps {
  onClick?: () => void;
  style?: React.CSSProperties;
  children: React.ReactNode;
  title?: string;
  disabled?: boolean;
}
export function Btn({ onClick, style: s, children, title, disabled }: BtnProps) {
  const [hov, setHov] = useState(false);
  return (
    <button
      title={title}
      disabled={disabled}
      onClick={onClick}
      onMouseEnter={() => setHov(true)}
      onMouseLeave={() => setHov(false)}
      style={{
        border: "none", background: "transparent",
        cursor: disabled ? "default" : "pointer",
        fontFamily: "inherit", color: T.textSec, transition: "all .15s",
        ...(hov && !disabled ? { background: "rgba(255,255,255,0.06)", color: T.text } : {}),
        ...s,
      }}
    >{children}</button>
  );
}

// ── Source chip ────────────────────────────────────────────────────────────
interface Source { title: string; page: number; chunk: string; }
interface SourceChipProps { src: Source; onClick: () => void; }
export function SourceChip({ src, onClick }: SourceChipProps) {
  const [hov, setHov] = useState(false);
  return (
    <button
      onClick={onClick}
      onMouseEnter={() => setHov(true)}
      onMouseLeave={() => setHov(false)}
      style={{
        display: "inline-flex", alignItems: "center", gap: 5,
        padding: "3px 10px 3px 8px", borderRadius: 20,
        fontSize: 11, fontFamily: "inherit", cursor: "pointer",
        background: hov ? "rgba(91,91,214,0.25)" : T.accentGlow,
        border: hov ? "1px solid rgba(91,91,214,0.5)" : "1px solid rgba(91,91,214,0.25)",
        color: "#a5b4fc", transition: "all .15s",
      }}
    >📄 {src.title} · p.{src.page}</button>
  );
}

// ── Typing dots ────────────────────────────────────────────────────────────
export function TypingDots() {
  return (
    <div style={{ display: "flex", gap: 4, padding: "10px 14px" }}>
      {[0, 1, 2].map(i => (
        <div key={i} style={{
          width: 6, height: 6, borderRadius: "50%", background: T.textMuted,
          animation: `dotPulse 1.4s ease-in-out ${i * 0.2}s infinite`,
        }} />
      ))}
    </div>
  );
}

// ── Toast notification ─────────────────────────────────────────────────────
interface ToastProps { message: string; type?: "success" | "error" | "info"; }
export function Toast({ message, type = "info" }: ToastProps) {
  const color = type === "success" ? T.success : type === "error" ? "#f87171" : T.accentLt;
  return (
    <div style={{
      position: "fixed", bottom: 24, left: "50%", transform: "translateX(-50%)",
      zIndex: 9999, padding: "10px 20px", borderRadius: 10,
      background: "#1a2235", border: `1px solid ${color}44`,
      color, fontSize: 13, fontWeight: 500,
      boxShadow: "0 8px 32px rgba(0,0,0,0.4)",
      animation: "fadeUp .2s ease forwards",
    }}>{message}</div>
  );
}

// ── Simple popover menu ────────────────────────────────────────────────────
interface MenuItem { label: string; icon: string; onClick: () => void; danger?: boolean; }
interface PopoverMenuProps { items: MenuItem[]; onClose: () => void; style?: React.CSSProperties; }
export function PopoverMenu({ items, onClose, style: s }: PopoverMenuProps) {
  return (
    <>
      <div onClick={onClose} style={{ position: "fixed", inset: 0, zIndex: 400 }} />
      <div style={{
        position: "absolute", zIndex: 500,
        background: "#141924", border: `1px solid ${T.border}`, borderRadius: 10,
        padding: 5, minWidth: 180, boxShadow: "0 20px 40px rgba(0,0,0,.5)",
        ...s,
      }}>
        {items.map(item => (
          <div
            key={item.label}
            onClick={() => { item.onClick(); onClose(); }}
            style={{
              padding: "8px 12px", borderRadius: 7, cursor: "pointer",
              display: "flex", alignItems: "center", gap: 9,
              fontSize: 13, color: item.danger ? "#f87171" : T.text,
              transition: "background .1s",
            }}
            onMouseEnter={e => { (e.currentTarget as HTMLDivElement).style.background = "rgba(255,255,255,.05)"; }}
            onMouseLeave={e => { (e.currentTarget as HTMLDivElement).style.background = "transparent"; }}
          >
            <span>{item.icon}</span> {item.label}
          </div>
        ))}
      </div>
    </>
  );
}
