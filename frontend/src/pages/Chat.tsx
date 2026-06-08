import { useState, useRef, useEffect, useCallback } from "react";
import { useNavigate } from "react-router-dom";
import { ChevronDown, Paperclip, ArrowUp, MoreHorizontal, Download, Clipboard, Trash2, X, ThumbsUp, ThumbsDown, FileText, Zap, Cpu, PanelLeftOpen } from "lucide-react";
import { MarkdownRenderer } from "../components/chat/MarkdownRenderer";
import { DocumentPreviewPane } from "../components/chat/DocumentPreviewPane";
import { ViewSourcesAccordion } from "../components/chat/ViewSourcesAccordion";
import { SettingsModal } from "../components/chat/SettingsModal";
import { motion, AnimatePresence } from "framer-motion";

// ── Constants ──────────────────────────────────────────────────────────────
const API = "http://localhost:8000/api/v1";

const MODELS = [
  { id: "auto",   label: "Auto",            sub: "Smart routing",  tag: "ROUTER" },
  { id: "gemini", label: "Gemini 1.5 Pro",  sub: "Google Cloud",   tag: "CLOUD"  },
  { id: "gpt4",   label: "GPT-4o",          sub: "OpenAI",         tag: "CLOUD"  },
  { id: "claude", label: "Claude 3.5",      sub: "Anthropic",      tag: "CLOUD"  },
  { id: "llama",  label: "Llama 3",         sub: "Local · Private", tag: "LOCAL"  },
];

const MODEL_PROVIDER_MAP: Record<string, string> = {
  auto: "auto", gemini: "gemini", gpt4: "openai", claude: "openai", llama: "ollama",
};

const CONVOS = [
  { id: 1, title: "Q3 Financial Analysis",     time: "2m ago",    pinned: true  },
  { id: 2, title: "Market Entry Strategy",     time: "1h ago",    pinned: false },
  { id: 3, title: "Competitive Benchmarking",  time: "3h ago",    pinned: false },
  { id: 4, title: "Risk Assessment Report",    time: "Yesterday", pinned: false },
  { id: 5, title: "Supply Chain Optimization", time: "2d ago",    pinned: false },
];

const INIT_MSGS: Msg[] = [
  { id: "1", role: "user", time: "2:34 PM", content: "Analyze the Q3 financial documents and identify key risk factors." },
  {
    id: "2", role: "ai", model: "gemini", time: "2:34 PM",
    content: "Based on the Q3 documents, I've identified **3 critical risk factors**:\n\n**Revenue Concentration Risk**\n67% of revenue is from 3 clients — a single exit could drop revenue 20–25%.\n\n**Supply Chain Volatility**\nRaw material costs up 18% YoY, compressing margins from 34% to 28%.\n\n**Regulatory Compliance Gap**\nESG mandates from Q1 2025 require ~$2.3M investment not yet budgeted.",
    sources: [
      { title: "Q3 Financial Report.pdf",    page: 14, chunk: "Revenue breakdown shows high concentration in top 3 accounts..." },
      { title: "Supply Chain Analysis.xlsx", page: 3,  chunk: "Material cost trend: +18% YoY..." },
    ],
  },
];

// ── Types ──────────────────────────────────────────────────────────────────
interface Source { title: string; page: number; chunk: string; }
interface Msg { id: string; role: "user" | "ai"; content: string; time: string; model?: string; sources?: Source[]; }

// ── Removed old renderMd function ──────────────────────────────────────────

function nowTime() { return new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }); }

function downloadBlob(content: string, name: string, mime: string) {
  const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(new Blob([content], { type: mime })), download: name });
  a.click(); URL.revokeObjectURL(a.href);
}

// ── CSS-in-JS styles injected once ───────────────────────────────────────
const GLOBAL_CSS = `
  @import url('https://fonts.googleapis.com/css2?family=Geist:wght@300;400;500;600;700&display=swap');
  *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
  html, body, #root { height: 100%; background: #0a0a0a; }
  ::-webkit-scrollbar { width: 4px; background: transparent; }
  ::-webkit-scrollbar-thumb { background: #2a2a2a; border-radius: 4px; }
  @keyframes fadeUp { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: translateY(0); } }
  @keyframes blink { 0%, 100% { opacity: 0.2; } 50% { opacity: 1; } }
  @keyframes spin { to { transform: rotate(360deg); } }
  .msg-anim { animation: fadeUp 0.2s ease forwards; }
  .dot-anim > div { animation: blink 1.2s ease-in-out infinite; }
`;

// ── Token tag ─────────────────────────────────────────────────────────────
function ModelTag({ tag }: { tag: string }) {
  const colors: Record<string, string> = { ROUTER: "#525252", CLOUD: "#3b3b3b", LOCAL: "#2d3b2d" };
  return (
    <span style={{ fontSize: 9, fontWeight: 700, letterSpacing: "0.08em", padding: "1px 5px", borderRadius: 3, background: colors[tag] || "#333", color: "#888", textTransform: "uppercase" }}>{tag}</span>
  );
}

// ── Main component ─────────────────────────────────────────────────────────
export default function Chat() {
  const navigate = useNavigate();
  const [msgs,        setMsgs       ] = useState<Msg[]>(INIT_MSGS);
  const [input,       setInput      ] = useState("");
  const [model,       setModel      ] = useState(MODELS[0]);
  const [modelOpen,   setModelOpen  ] = useState(false);
  const [moreOpen,    setMoreOpen   ] = useState(false);
  const [sidebar,     setSidebar    ] = useState(true);
  const [activeConv,  setActiveConv ] = useState(1);
  const [streaming,   setStreaming  ] = useState(false);
  const [isTyping,    setIsTyping   ] = useState(false);
  const [focusSrc,    setFocusSrc  ] = useState<Source | null>(null);
  const [toast,       setToast      ] = useState<string | null>(null);
  const [uploadMsg,   setUploadMsg  ] = useState<string | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [isPreviewOpen, setIsPreviewOpen] = useState(false);
  const [isDragging, setIsDragging] = useState(false);
  
  // Update focus source to also open the preview pane
  const handleCitationClick = (_docId: string, source: any) => {
    setFocusSrc(source);
    setIsPreviewOpen(true);
  };

  const bottomRef    = useRef<HTMLDivElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const textareaRef  = useRef<HTMLTextAreaElement>(null);

  // Inject global styles once
  useEffect(() => {
    const s = document.createElement("style");
    s.textContent = GLOBAL_CSS;
    document.head.prepend(s);
  }, []);

  useEffect(() => { bottomRef.current?.scrollIntoView({ behavior: "smooth" }); }, [msgs, isTyping]);

  // Auto-dismiss toast
  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 2800);
    return () => clearTimeout(t);
  }, [toast]);

  // Auto-resize textarea
  useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
      textareaRef.current.style.height = Math.min(textareaRef.current.scrollHeight, 200) + "px";
    }
  }, [input]);

  // ── Send message ──────────────────────────────────────────────────────
  const send = useCallback(async () => {
    const text = input.trim();
    if (!text || isTyping) return;
    setMsgs(prev => [...prev, { id: Date.now().toString(), role: "user", content: text, time: nowTime() }]);
    setInput("");
    setIsTyping(true);

    const provider = MODEL_PROVIDER_MAP[model.id] ?? "auto";

    if (streaming) {
      const aid = (Date.now() + 1).toString();
      setMsgs(prev => [...prev, { id: aid, role: "ai", model: model.id, content: "", time: nowTime(), sources: [] }]);
      setIsTyping(false);
      try {
        const res = await fetch(`${API}/query/stream`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ query: text, top_k: 5, model_provider: provider }),
        });
        if (!res.body) throw new Error();
        const reader = res.body.getReader();
        const dec = new TextDecoder();
        let buf = "";
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          for (const line of dec.decode(value, { stream: true }).split("\n")) {
            if (!line.startsWith("data: ")) continue;
            const d = line.slice(6);
            if (d === "[DONE]") break;
            buf += d;
            setMsgs(prev => prev.map(m => m.id === aid ? { ...m, content: buf } : m));
          }
        }
      } catch { setMsgs(prev => prev.map(m => m.id === aid ? { ...m, content: "Stream error — check backend." } : m)); }
    } else {
      try {
        const res = await fetch(`${API}/query`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ query: text, top_k: 5, use_pro_model: false, debug: true, model_provider: provider }),
        });
        if (!res.ok) throw new Error();
        const data = await res.json();
        setMsgs(prev => [...prev, {
          id: data.answer_id ?? Date.now().toString(), role: "ai", model: model.id,
          content: data.answer, time: nowTime(),
          sources: data.citations?.map((c: any) => ({ title: c.doc_id, page: c.page_number ?? 1, chunk: c.text_snippet })) ?? [],
        }]);
      } catch {
        setMsgs(prev => [...prev, { id: Date.now().toString(), role: "ai", model: model.id, content: "Backend connection failed — is the API running on port 8000?", time: nowTime(), sources: [] }]);
      } finally { setIsTyping(false); }
    }
  }, [input, model, streaming, isTyping]);

  const handleKey = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
  };

  // ── File upload ───────────────────────────────────────────────────────
  // ── Drag & Drop Handlers ─────────────────────────────────────────────
  const handleDragOver = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(true);
  };
  const handleDragLeave = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(false);
  };
  const handleDrop = async (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(false);
    const file = e.dataTransfer.files?.[0];
    if (!file) return;
    await processFileUpload(file);
  };

  const processFileUpload = async (file: File) => {
    setUploadMsg(`Uploading ${file.name}…`);
    const form = new FormData();
    form.append("file", file);
    form.append("sensitivity_label", "internal");
    form.append("tags", "chat-upload");
    form.append("allowed_roles", "viewer");
    try {
      const res = await fetch(`${API}/documents/upload`, { method: "POST", body: form });
      if (!res.ok) throw new Error((await res.json()).detail || "Upload failed");
      const data = await res.json();
      if (data.status === "duplicate") { setUploadMsg(null); setToast("Already in knowledge base"); return; }
      setUploadMsg("Indexing…");
      let tries = 0;
      const poll = setInterval(async () => {
        tries++;
        const jr = await fetch(`${API}/documents/job/${data.job_id}`).then(r => r.json()).catch(() => ({}));
        if (jr.status === "completed") { clearInterval(poll); setUploadMsg(null); setToast(`"${file.name}" indexed — ${jr.chunks_processed} chunks`); }
        else if (jr.status === "failed") { clearInterval(poll); setUploadMsg(null); setToast("Ingestion failed"); }
        else if (tries > 30) { clearInterval(poll); setUploadMsg(null); setToast("Indexing in progress…"); }
      }, 2000);
    } catch (err: any) { setUploadMsg(null); setToast(err.message); }
  };

  const handleFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    e.target.value = "";
    await processFileUpload(file);
  };

  // ── Shared style tokens ───────────────────────────────────────────────
  const bg       = "#0a0a0a";
  const surface  = "#111111";
  const border   = "#1f1f1f";
  const text     = "#e5e5e5";
  const textMid  = "#737373";
  const textDim  = "#404040";
  const accent   = "#ffffff";

  // ── Sidebar ───────────────────────────────────────────────────────────
  const Sidebar = (
    <div style={{
      width: sidebar ? 240 : 0, flexShrink: 0, overflow: "hidden",
      transition: "width 0.25s cubic-bezier(0.4,0,0.2,1)",
      background: surface, borderRight: `1px solid ${border}`,
      display: "flex", flexDirection: "column",
    }}>
      {/* Brand */}
      <div style={{ padding: "16px 16px 12px", borderBottom: `1px solid ${border}` }}>
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <div style={{ width: 24, height: 24, borderRadius: 5, background: accent, display: "flex", alignItems: "center", justifyContent: "center" }}>
            <span style={{ color: "#000", fontSize: 12, fontWeight: 800 }}>N</span>
          </div>
          <span style={{ fontSize: 14, fontWeight: 600, color: text, whiteSpace: "nowrap", letterSpacing: "-0.02em" }}>Nexus AI</span>
          <span style={{ marginLeft: "auto", fontSize: 9, fontWeight: 700, color: textDim, letterSpacing: "0.1em", border: `1px solid ${textDim}`, padding: "1px 5px", borderRadius: 3 }}>ENT</span>
        </div>
      </div>

      {/* New chat */}
      <div style={{ padding: "10px 10px 4px" }}>
        <button
          onClick={() => { setActiveConv(0); setMsgs([]); }}
          style={{ width: "100%", padding: "7px 12px", background: "transparent", border: `1px solid ${border}`, borderRadius: 7, fontSize: 12.5, color: textMid, cursor: "pointer", textAlign: "left", transition: "all 0.15s", fontFamily: "inherit" }}
          onMouseEnter={e => { (e.currentTarget as HTMLButtonElement).style.background = "#181818"; (e.currentTarget as HTMLButtonElement).style.color = text; }}
          onMouseLeave={e => { (e.currentTarget as HTMLButtonElement).style.background = "transparent"; (e.currentTarget as HTMLButtonElement).style.color = textMid; }}
        >+ New conversation</button>
      </div>

      {/* Conversations */}
      <div style={{ flex: 1, overflowY: "auto", padding: "4px 8px" }}>
        {[{ label: "Pinned", items: CONVOS.filter(c => c.pinned) }, { label: "Recent", items: CONVOS.filter(c => !c.pinned) }]
          .map(({ label, items }) => (
            <div key={label}>
              <p style={{ fontSize: 10, fontWeight: 600, color: textDim, letterSpacing: "0.1em", textTransform: "uppercase", padding: "10px 8px 4px" }}>{label}</p>
              {items.map(conv => {
                const active = activeConv === conv.id;
                return (
                  <div key={conv.id} onClick={() => setActiveConv(conv.id)}
                    style={{ padding: "7px 9px", borderRadius: 6, marginBottom: 1, cursor: "pointer", transition: "background 0.1s", background: active ? "#1a1a1a" : "transparent" }}
                    onMouseEnter={e => { if (!active) (e.currentTarget as HTMLDivElement).style.background = "#161616"; }}
                    onMouseLeave={e => { if (!active) (e.currentTarget as HTMLDivElement).style.background = "transparent"; }}
                  >
                    <p style={{ fontSize: 12.5, fontWeight: active ? 500 : 400, color: active ? text : textMid, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{conv.title}</p>
                    <p style={{ fontSize: 11, color: textDim, marginTop: 1 }}>{conv.time}</p>
                  </div>
                );
              })}
            </div>
          ))}
      </div>

      {/* Bottom nav */}
      <div style={{ padding: "8px 8px 14px", borderTop: `1px solid ${border}` }}>
        {[{ label: "Knowledge Base", action: () => navigate("/documents") }, { label: "Admin", action: () => navigate("/admin") }, { label: "Settings", action: () => setSettingsOpen(true) }]
          .map(item => (
            <button key={item.label} onClick={item.action}
              style={{ width: "100%", padding: "7px 9px", background: "transparent", border: "none", borderRadius: 6, fontSize: 12.5, color: textMid, cursor: "pointer", textAlign: "left", display: "block", transition: "all 0.1s", fontFamily: "inherit" }}
              onMouseEnter={e => { (e.currentTarget as HTMLButtonElement).style.background = "#161616"; (e.currentTarget as HTMLButtonElement).style.color = text; }}
              onMouseLeave={e => { (e.currentTarget as HTMLButtonElement).style.background = "transparent"; (e.currentTarget as HTMLButtonElement).style.color = textMid; }}
            >{item.label}</button>
          ))}
      </div>
    </div>
  );

  // ── Top bar (minimal) ─────────────────────────────────────────────────
  const TopBar = (
    <div style={{ height: 44, display: "flex", alignItems: "center", padding: "0 16px", borderBottom: `1px solid ${border}`, background: bg, flexShrink: 0 }}>
      <button onClick={() => setSidebar(s => !s)}
        style={{ background: "none", border: "none", cursor: "pointer", padding: "4px 6px", borderRadius: 5, color: textMid, display: "flex", alignItems: "center", transition: "all 0.15s" }}
        onMouseEnter={e => { (e.currentTarget as HTMLButtonElement).style.background = "#181818"; (e.currentTarget as HTMLButtonElement).style.color = text; }}
        onMouseLeave={e => { (e.currentTarget as HTMLButtonElement).style.background = "none"; (e.currentTarget as HTMLButtonElement).style.color = textMid; }}>
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/></svg>
      </button>

      {!isPreviewOpen && (
        <button onClick={() => setIsPreviewOpen(true)}
          style={{ marginLeft: 8, background: "none", border: "none", cursor: "pointer", padding: "4px 6px", borderRadius: 5, color: textMid, display: "flex", alignItems: "center", transition: "all 0.15s" }}
          onMouseEnter={e => { (e.currentTarget as HTMLButtonElement).style.background = "#181818"; (e.currentTarget as HTMLButtonElement).style.color = text; }}
          onMouseLeave={e => { (e.currentTarget as HTMLButtonElement).style.background = "none"; (e.currentTarget as HTMLButtonElement).style.color = textMid; }}>
          <PanelLeftOpen size={16} />
        </button>
      )}

      <span style={{ flex: 1, textAlign: "center", fontSize: 13, fontWeight: 500, color: textMid, letterSpacing: "-0.01em" }}>
        {activeConv ? CONVOS.find(c => c.id === activeConv)?.title : "New Conversation"}
      </span>

      {/* More menu */}
      <div style={{ position: "relative" }}>
        <button onClick={() => setMoreOpen(o => !o)}
          style={{ background: "none", border: "none", cursor: "pointer", padding: "4px 6px", borderRadius: 5, color: textMid, display: "flex", alignItems: "center", transition: "all 0.15s" }}
          onMouseEnter={e => { (e.currentTarget as HTMLButtonElement).style.background = "#181818"; (e.currentTarget as HTMLButtonElement).style.color = text; }}
          onMouseLeave={e => { (e.currentTarget as HTMLButtonElement).style.background = "none"; (e.currentTarget as HTMLButtonElement).style.color = textMid; }}>
          <MoreHorizontal size={16} />
        </button>
        {moreOpen && (
          <>
            <div onClick={() => setMoreOpen(false)} style={{ position: "fixed", inset: 0, zIndex: 40 }} />
            <div style={{ position: "absolute", top: "calc(100% + 6px)", right: 0, zIndex: 50, background: "#161616", border: `1px solid ${border}`, borderRadius: 9, padding: 4, minWidth: 180, boxShadow: "0 8px 32px rgba(0,0,0,0.6)" }}>
              {[
                { label: "Export as TXT", icon: <Download size={13} />, action: () => { downloadBlob(msgs.map(m => `[${m.time}] ${m.role === "user" ? "You" : "AI"}\n${m.content}`).join("\n\n---\n\n"), `chat-${Date.now()}.txt`, "text/plain"); setToast("Exported"); } },
                { label: "Export as JSON", icon: <Clipboard size={13} />, action: () => { downloadBlob(JSON.stringify(msgs, null, 2), `chat-${Date.now()}.json`, "application/json"); setToast("Exported"); } },
                { label: "Copy last reply", icon: <Clipboard size={13} />, action: () => { const last = [...msgs].reverse().find(m => m.role === "ai"); if (last) { navigator.clipboard.writeText(last.content); setToast("Copied"); } } },
                { label: "Clear chat", icon: <Trash2 size={13} />, action: () => { setMsgs([]); setToast("Cleared"); }, danger: true },
              ].map(item => (
                <button key={item.label} onClick={() => { item.action(); setMoreOpen(false); }}
                  style={{ width: "100%", display: "flex", alignItems: "center", gap: 9, padding: "7px 12px", background: "none", border: "none", borderRadius: 6, fontSize: 12.5, color: (item as any).danger ? "#f87171" : textMid, cursor: "pointer", fontFamily: "inherit", transition: "all 0.1s", textAlign: "left" }}
                  onMouseEnter={e => { (e.currentTarget as HTMLButtonElement).style.background = "#222"; (e.currentTarget as HTMLButtonElement).style.color = (item as any).danger ? "#f87171" : text; }}
                  onMouseLeave={e => { (e.currentTarget as HTMLButtonElement).style.background = "none"; (e.currentTarget as HTMLButtonElement).style.color = (item as any).danger ? "#f87171" : textMid; }}
                >{item.icon}{item.label}</button>
              ))}
            </div>
          </>
        )}
      </div>
    </div>
  );

  // ── Messages ──────────────────────────────────────────────────────────
  const Messages = (
    <div style={{ flex: 1, overflowY: "auto", padding: "32px 0 0" }}>
      <div style={{ maxWidth: 700, margin: "0 auto", padding: "0 24px" }}>
        {msgs.length === 0 && (
          <div style={{ textAlign: "center", paddingTop: "20vh", color: textDim }}>
            <p style={{ fontSize: 22, fontWeight: 600, color: textMid, marginBottom: 8, letterSpacing: "-0.02em" }}>What can I help with?</p>
            <p style={{ fontSize: 14, color: textDim }}>Ask anything about your uploaded documents.</p>
          </div>
        )}

        {msgs.map(msg => (
          <div key={msg.id} className="msg-anim" style={{ marginBottom: 28 }}>
            {msg.role === "user" ? (
              <div style={{ display: "flex", justifyContent: "flex-end" }}>
                <div style={{ maxWidth: "72%", padding: "10px 15px", background: "#1f1f1f", borderRadius: "18px 18px 4px 18px", fontSize: 14, lineHeight: 1.65, color: text }}>
                  {msg.content}
                </div>
              </div>
            ) : (
              <div>
                {/* AI label */}
                <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 8 }}>
                  <div style={{ width: 20, height: 20, borderRadius: "50%", background: accent, display: "flex", alignItems: "center", justifyContent: "center" }}>
                    <span style={{ fontSize: 9, fontWeight: 800, color: "#000" }}>N</span>
                  </div>
                  <span style={{ fontSize: 12, fontWeight: 500, color: textMid }}>Nexus AI</span>
                  {msg.model && <span style={{ fontSize: 11, color: textDim }}>· {MODELS.find(m => m.id === msg.model)?.label}</span>}
                  <span style={{ marginLeft: "auto", fontSize: 11, color: textDim }}>{msg.time}</span>
                </div>

                {/* Content */}
                <div style={{ paddingLeft: 28, fontSize: 14, color: text, lineHeight: 1.7 }}>
                  <MarkdownRenderer content={msg.content} sources={msg.sources} onCitationClick={handleCitationClick} />

                  {/* Sources Accordion */}
                  <ViewSourcesAccordion sources={msg.sources || []} onCitationClick={handleCitationClick} />

                  {/* Feedback row */}
                  <div style={{ display: "flex", gap: 6, marginTop: 10 }}>
                    {[
                      { icon: <ThumbsUp size={13} />, rating: 5, tip: "Helpful" },
                      { icon: <ThumbsDown size={13} />, rating: 1, tip: "Not helpful" },
                    ].map(fb => (
                      <button key={fb.rating} title={fb.tip}
                        onClick={async () => { try { await fetch(`${API}/query/feedback/${msg.id}?rating=${fb.rating}`, { method: "POST" }); setToast(fb.rating === 5 ? "Thanks!" : "Noted"); } catch { setToast("Feedback failed"); } }}
                        style={{ background: "none", border: "none", cursor: "pointer", padding: "3px 5px", borderRadius: 4, color: textDim, display: "flex", alignItems: "center", transition: "all 0.15s" }}
                        onMouseEnter={e => { (e.currentTarget as HTMLButtonElement).style.background = "#1a1a1a"; (e.currentTarget as HTMLButtonElement).style.color = textMid; }}
                        onMouseLeave={e => { (e.currentTarget as HTMLButtonElement).style.background = "none"; (e.currentTarget as HTMLButtonElement).style.color = textDim; }}
                      >{fb.icon}</button>
                    ))}
                  </div>
                </div>
              </div>
            )}
          </div>
        ))}

        {/* Typing indicator */}
        {isTyping && (
          <div className="msg-anim" style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 24, paddingLeft: 0 }}>
            <div style={{ width: 20, height: 20, borderRadius: "50%", background: accent, display: "flex", alignItems: "center", justifyContent: "center" }}>
              <span style={{ fontSize: 9, fontWeight: 800, color: "#000" }}>N</span>
            </div>
            <div className="dot-anim" style={{ display: "flex", gap: 4, padding: "6px 10px", background: "#161616", borderRadius: 10, border: `1px solid ${border}` }}>
              {[0, 150, 300].map(d => <div key={d} style={{ width: 5, height: 5, borderRadius: "50%", background: textMid, animationDelay: `${d}ms` }} />)}
            </div>
          </div>
        )}

        {/* We moved source detail card to DocumentPreviewPane */}

        <div ref={bottomRef} style={{ height: 160 }} />
      </div>
    </div>
  );

  // ── Floating chat bar ─────────────────────────────────────────────────
  const ChatBar = (
    <div style={{ position: "absolute", bottom: 24, left: sidebar ? 240 : 0, right: 0, transition: "left 0.25s cubic-bezier(0.4,0,0.2,1)", display: "flex", justifyContent: "center", pointerEvents: "none", zIndex: 10 }}>
      <div style={{ width: "100%", maxWidth: 700, padding: "0 24px", pointerEvents: "all" }}>
        {/* Upload progress pill */}
        {uploadMsg && (
          <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 8, padding: "6px 14px", background: "#161616", border: `1px solid ${border}`, borderRadius: 20, fontSize: 12, color: textMid }}>
            <div style={{ width: 12, height: 12, border: "2px solid #404040", borderTopColor: text, borderRadius: "50%", animation: "spin 0.8s linear infinite" }} />
            {uploadMsg}
            <button onClick={() => setUploadMsg(null)} style={{ marginLeft: "auto", background: "none", border: "none", cursor: "pointer", color: textDim, display: "flex" }}><X size={12} /></button>
          </div>
        )}

        {/* Input pill */}
        <div style={{ background: surface, border: `1px solid ${border}`, borderRadius: 16, overflow: "hidden", boxShadow: "0 0 0 1px #0a0a0a, 0 8px 32px rgba(0,0,0,0.5)", display: "flex", flexDirection: "column" }}>
          
          {/* Top row controls (Inside the pill) */}
          <div style={{ display: "flex", alignItems: "center", padding: "8px 12px 4px" }}>
            <div style={{ position: "relative" }}>
              <button onClick={() => setModelOpen(o => !o)}
                style={{ display: "inline-flex", alignItems: "center", gap: 5, padding: "3px 8px", background: "transparent", border: "none", borderRadius: 6, fontSize: 12, color: textMid, cursor: "pointer", fontFamily: "inherit", transition: "all 0.15s" }}
                onMouseEnter={e => { (e.currentTarget as HTMLButtonElement).style.background = "#1f1f1f"; (e.currentTarget as HTMLButtonElement).style.color = text; }}
                onMouseLeave={e => { (e.currentTarget as HTMLButtonElement).style.background = "transparent"; (e.currentTarget as HTMLButtonElement).style.color = textMid; }}
              >
                {model.id === "auto" ? <Zap size={12} /> : model.id === "llama" ? <Cpu size={12} /> : null}
                {model.label}
                <ModelTag tag={model.tag} />
                <ChevronDown size={11} style={{ opacity: 0.5 }} />
              </button>

              {modelOpen && (
                <>
                  <div onClick={() => setModelOpen(false)} style={{ position: "fixed", inset: 0, zIndex: 40 }} />
                  <div style={{ position: "absolute", bottom: "calc(100% + 8px)", left: 0, zIndex: 50, background: "#161616", border: `1px solid ${border}`, borderRadius: 10, padding: 4, minWidth: 220, boxShadow: "0 -8px 32px rgba(0,0,0,0.6)" }}>
                    {MODELS.map(m => {
                      const sel = model.id === m.id;
                      return (
                        <button key={m.id} onClick={() => { setModel(m); setModelOpen(false); }}
                          style={{ width: "100%", display: "flex", alignItems: "center", gap: 10, padding: "8px 12px", background: sel ? "#1f1f1f" : "none", border: "none", borderRadius: 7, fontSize: 13, color: sel ? text : textMid, cursor: "pointer", fontFamily: "inherit", transition: "all 0.1s", textAlign: "left" }}
                          onMouseEnter={e => { if (!sel) { (e.currentTarget as HTMLButtonElement).style.background = "#1a1a1a"; (e.currentTarget as HTMLButtonElement).style.color = text; } }}
                          onMouseLeave={e => { if (!sel) { (e.currentTarget as HTMLButtonElement).style.background = "none"; (e.currentTarget as HTMLButtonElement).style.color = textMid; } }}
                        >
                          <div style={{ flex: 1 }}>
                            <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                              {m.id === "auto" && <Zap size={12} />}
                              {m.id === "llama" && <Cpu size={12} />}
                              <span style={{ fontWeight: 500 }}>{m.label}</span>
                              <ModelTag tag={m.tag} />
                            </div>
                            <p style={{ fontSize: 11, color: textDim, marginTop: 1 }}>{m.sub}</p>
                          </div>
                          {sel && <span style={{ color: text, fontSize: 12 }}>✓</span>}
                        </button>
                      );
                    })}
                  </div>
                </>
              )}
            </div>

            {/* Streaming toggle */}
            <button onClick={() => { setStreaming(s => !s); setToast(streaming ? "Streaming off" : "Streaming on"); }}
              style={{ marginLeft: 4, display: "inline-flex", alignItems: "center", gap: 5, padding: "3px 8px", background: streaming ? "#1a1a1a" : "transparent", border: "none", borderRadius: 6, fontSize: 12, color: streaming ? text : textMid, cursor: "pointer", fontFamily: "inherit", transition: "all 0.15s" }}
              onMouseEnter={e => { (e.currentTarget as HTMLButtonElement).style.background = "#1f1f1f"; (e.currentTarget as HTMLButtonElement).style.color = text; }}
              onMouseLeave={e => { (e.currentTarget as HTMLButtonElement).style.background = streaming ? "#1a1a1a" : "transparent"; (e.currentTarget as HTMLButtonElement).style.color = streaming ? text : textMid; }}
            >
              <span style={{ display: "inline-block", width: 6, height: 6, borderRadius: "50%", background: streaming ? "#34d399" : textDim }} />
              Stream
            </button>
          </div>

          <div style={{ display: "flex", alignItems: "flex-end", gap: 8, padding: "4px 12px 10px" }}>
            {/* Attach */}
            <button onClick={() => fileInputRef.current?.click()}
              style={{ flexShrink: 0, background: "none", border: "none", cursor: "pointer", padding: "4px", color: textDim, display: "flex", alignItems: "center", borderRadius: 5, transition: "all 0.15s", marginBottom: 2 }}
              onMouseEnter={e => { (e.currentTarget as HTMLButtonElement).style.color = textMid; (e.currentTarget as HTMLButtonElement).style.background = "#1a1a1a"; }}
              onMouseLeave={e => { (e.currentTarget as HTMLButtonElement).style.color = textDim; (e.currentTarget as HTMLButtonElement).style.background = "none"; }}
              title="Attach document"
            ><Paperclip size={16} /></button>

            <input ref={fileInputRef} type="file" accept=".pdf,.docx,.md,.txt,.html,.yaml,.yml" onChange={handleFile} style={{ display: "none" }} />

            {/* Textarea */}
            <textarea
              ref={textareaRef}
              value={input}
              onChange={e => setInput(e.target.value)}
              onKeyDown={handleKey}
              placeholder="Message Nexus AI…"
              rows={1}
              style={{ flex: 1, background: "none", border: "none", outline: "none", resize: "none", color: text, fontSize: 14, lineHeight: 1.6, fontFamily: "Geist, system-ui, sans-serif", overflowY: "hidden", maxHeight: 200, padding: 0, caretColor: text }}
            />

            {/* Send */}
            <button onClick={send} disabled={!input.trim() || isTyping}
              style={{ flexShrink: 0, width: 32, height: 32, borderRadius: 8, border: "none", background: input.trim() && !isTyping ? accent : "#1f1f1f", cursor: input.trim() && !isTyping ? "pointer" : "default", display: "flex", alignItems: "center", justifyContent: "center", transition: "all 0.15s", marginBottom: 0 }}
            >
              <ArrowUp size={15} color={input.trim() && !isTyping ? "#000" : textDim} />
            </button>
          </div>
        </div>

        <p style={{ textAlign: "center", fontSize: 11, color: textDim, marginTop: 8 }}>
          Nexus AI can make mistakes — verify important information
        </p>
      </div>
    </div>
  );

  // ── Toast ─────────────────────────────────────────────────────────────
  const Toast = toast && (
    <div style={{ position: "fixed", bottom: 28, left: "50%", transform: "translateX(-50%)", zIndex: 999, padding: "8px 16px", background: "#1f1f1f", border: `1px solid ${border}`, borderRadius: 8, fontSize: 12.5, color: textMid, boxShadow: "0 4px 24px rgba(0,0,0,0.4)", whiteSpace: "nowrap" }}>
      {toast}
    </div>
  );

  // ── Root layout ───────────────────────────────────────────────────────
  return (
    <div style={{ display: "flex", height: "100vh", background: bg, color: text, fontFamily: "Geist, system-ui, sans-serif", overflow: "hidden" }}>
      {Toast}
      <SettingsModal open={settingsOpen} onOpenChange={setSettingsOpen} />
      {(modelOpen || moreOpen) && <div onClick={() => { setModelOpen(false); setMoreOpen(false); }} style={{ position: "fixed", inset: 0, zIndex: 30 }} />}

      {Sidebar}

      {/* Split View Container */}
      <div 
        style={{ flex: 1, display: "flex", position: "relative", overflow: "hidden", minWidth: 0 }}
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
      >
        {isDragging && (
          <div className="absolute inset-0 z-50 bg-indigo-500/10 backdrop-blur-sm border-2 border-dashed border-indigo-500 flex flex-col items-center justify-center text-indigo-400">
            <FileText className="w-12 h-12 mb-4 animate-bounce" />
            <h3 className="text-xl font-semibold">Drop PDF, Markdown, or Text files here</h3>
            <p className="text-sm opacity-80 mt-2">Files will be parsed and added to your Context Zone instantly.</p>
          </div>
        )}

        {/* Main area */}
        <div style={{ flex: 1, display: "flex", flexDirection: "column", position: "relative", overflow: "hidden", minWidth: 0 }}>
          {TopBar}
          {Messages}
          {ChatBar}
        </div>
        
        {/* Document Preview Pane */}
        <AnimatePresence initial={false}>
          {isPreviewOpen && (
            <motion.div
              initial={{ width: 0, opacity: 0 }}
              animate={{ width: "50%", opacity: 1 }}
              exit={{ width: 0, opacity: 0 }}
              transition={{ type: "spring", bounce: 0, duration: 0.4 }}
              style={{ borderLeft: `1px solid ${border}`, overflow: "hidden", flexShrink: 0 }}
            >
              <div style={{ width: "100%", height: "100%", minWidth: 300 }}>
                <DocumentPreviewPane 
                  documentId={focusSrc?.title || null}
                  sourceText={focusSrc?.chunk}
                  onClose={() => setIsPreviewOpen(false)}
                />
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </div>
  );
}
