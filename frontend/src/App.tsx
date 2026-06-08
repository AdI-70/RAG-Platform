import React from 'react';
import { BrowserRouter as Router, Routes, Route, Link, useLocation } from 'react-router-dom';
import { FileText, Database, Shield, Settings } from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';

import NexusDashboard from './pages/Chat';  // full-screen dashboard
import Documents from './pages/Documents';
import { AdminDashboard } from './pages/AdminDashboard';

// ── Shell sidebar used only for non-chat routes ───────────────────────────
const ShellSidebar = () => {
  const location = useLocation();
  const navItems = [
    { path: '/documents', label: 'Knowledge Base', icon: <FileText size={20} /> },
    { path: '/evals',     label: 'Evaluation',     icon: <Database size={20} /> },
    { path: '/admin',     label: 'Admin Dashboard', icon: <Shield size={20} /> },
    { path: '/settings',  label: 'Settings',        icon: <Settings size={20} /> },
  ];

  return (
    <div
      className="flex flex-col p-6 z-10 shrink-0"
      style={{
        width: 240,
        background: "#0b0f18",
        borderRight: "1px solid rgba(255,255,255,0.06)",
      }}
    >
      <div className="flex items-center gap-3 mb-10">
        <div
          className="w-8 h-8 rounded-lg flex items-center justify-center font-bold text-white text-sm"
          style={{ background: "linear-gradient(135deg, #5b5bd6, #818cf8)" }}
        >N</div>
        <span className="font-bold text-slate-100 text-sm tracking-tight">Nexus AI</span>
      </div>

      <div className="flex flex-col gap-1">
        {navItems.map(item => {
          const isActive = location.pathname === item.path;
          return (
            <Link
              key={item.path}
              to={item.path}
              className="relative flex items-center gap-3 px-4 py-3 rounded-xl no-underline transition-all duration-200"
              style={{
                color:      isActive ? "#c7d2fe" : "#8892a4",
                background: isActive ? "rgba(91,91,214,0.12)" : "transparent",
                borderLeft: isActive ? "2px solid #5b5bd6" : "2px solid transparent",
                fontSize: 13,
              }}
            >
              {item.icon}
              {item.label}
            </Link>
          );
        })}
      </div>

      <div className="mt-auto p-3 rounded-xl flex items-center gap-3" style={{ background: "rgba(255,255,255,0.03)", border: "1px solid rgba(255,255,255,0.06)" }}>
        <div className="w-8 h-8 rounded-full flex items-center justify-center font-semibold text-white shrink-0 text-sm" style={{ background: "#5b5bd6" }}>A</div>
        <div className="overflow-hidden">
          <p className="text-sm font-medium text-slate-200 m-0 truncate">admin@example.com</p>
          <p className="text-xs m-0" style={{ color: "#3d4a5c" }}>Superuser</p>
        </div>
      </div>
    </div>
  );
};

// ── Layout wrapper for non-chat pages ─────────────────────────────────────
const ShellLayout = ({ children }: { children: React.ReactNode }) => (
  <div className="flex h-screen overflow-hidden" style={{ background: "#060a10", color: "#e2e8f0" }}>
    <ShellSidebar />
    <div className="flex-1 overflow-auto">
      <AnimatePresence mode="wait">
        <motion.div
          key={window.location.pathname}
          initial={{ opacity: 0, y: 6 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -6 }}
          transition={{ duration: 0.18 }}
          className="h-full"
        >
          {children}
        </motion.div>
      </AnimatePresence>
    </div>
  </div>
);

// ── Root app — chat gets full viewport, others use the shell ──────────────
function App() {
  return (
    <Router>
      <Routes>
        {/* Full-screen dashboard — no outer chrome */}
        <Route path="/" element={<NexusDashboard />} />

        {/* Pages using the shell sidebar */}
        <Route path="/documents" element={<ShellLayout><Documents /></ShellLayout>} />
        <Route path="/admin"     element={<ShellLayout><AdminDashboard /></ShellLayout>} />
        <Route path="*"          element={
          <ShellLayout>
            <div style={{ padding: "3rem", fontFamily: "'Plus Jakarta Sans', sans-serif" }}>
              <h1 style={{ color: "#e2e8f0" }}>Coming Soon</h1>
              <p style={{ color: "#8892a4" }}>This module is under construction.</p>
            </div>
          </ShellLayout>
        } />
      </Routes>
    </Router>
  );
}

export default App;
