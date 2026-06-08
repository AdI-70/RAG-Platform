import React, { useState, useEffect, useRef } from 'react';
import { Upload, Search, MoreVertical, Clock, HardDrive, Trash2, X, CheckCircle, AlertCircle, Loader } from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';

const API = "http://localhost:8000/api/v1";

interface Document {
  id: string;
  title: string;
  file_type: string;
  sensitivity_label: string;
  status: string;
  chunk_count: number;
  created_at: string;
  tags: string[];
}

interface UploadState {
  filename: string;
  status: 'uploading' | 'processing' | 'completed' | 'failed';
  message: string;
}

export default function Documents() {
  const [documents, setDocuments] = useState<Document[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [searchQuery, setSearchQuery] = useState('');
  const [sensitivityFilter, setSensitivityFilter] = useState('all');
  const [openMenuId, setOpenMenuId] = useState<string | null>(null);
  const [uploadState, setUploadState] = useState<UploadState | null>(null);
  const [toast, setToast] = useState<{ msg: string; type: 'success' | 'error' | 'info' } | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const showToast = (msg: string, type: 'success' | 'error' | 'info' = 'info') => {
    setToast({ msg, type });
    setTimeout(() => setToast(null), 3500);
  };

  const fetchDocuments = async () => {
    setIsLoading(true);
    try {
      const res = await fetch(`${API}/documents?limit=50`);
      if (res.ok) {
        const data = await res.json();
        setDocuments(data.documents);
      } else {
        throw new Error('Not OK');
      }
    } catch {
      // Mock data when backend isn't authenticated/running
      setDocuments([
        { id: '1', title: 'api_security_standards',   file_type: 'md',   sensitivity_label: 'internal',    status: 'ready',      chunk_count: 14, created_at: new Date().toISOString(), tags: ['seed', 'security'] },
        { id: '2', title: 'db_alert_runbook',         file_type: 'md',   sensitivity_label: 'restricted',  status: 'ready',      chunk_count: 8,  created_at: new Date().toISOString(), tags: ['seed', 'ops'] },
        { id: '3', title: 'fastapi_tutorial',         file_type: 'md',   sensitivity_label: 'public',      status: 'ready',      chunk_count: 45, created_at: new Date().toISOString(), tags: ['seed', 'dev'] },
        { id: '4', title: 'Q3_Financial_Report',      file_type: 'pdf',  sensitivity_label: 'confidential',status: 'ready',      chunk_count: 82, created_at: new Date().toISOString(), tags: ['finance'] },
        { id: '5', title: 'Supply_Chain_Analysis',    file_type: 'xlsx', sensitivity_label: 'internal',    status: 'processing', chunk_count: 0,  created_at: new Date().toISOString(), tags: ['ops'] },
      ]);
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => { fetchDocuments(); }, []);

  // ── Upload handler ──────────────────────────────────────────────────────
  const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    e.target.value = '';

    setUploadState({ filename: file.name, status: 'uploading', message: `Uploading ${file.name}…` });

    const formData = new FormData();
    formData.append('file', file);
    formData.append('sensitivity_label', 'internal');
    formData.append('tags', 'uploaded');
    formData.append('allowed_roles', 'viewer');

    try {
      const res = await fetch(`${API}/documents/upload`, { method: 'POST', body: formData });
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || 'Upload failed');
      }
      const data = await res.json();

      if (data.status === 'duplicate') {
        setUploadState({ filename: file.name, status: 'failed', message: 'Duplicate — already in knowledge base' });
        setTimeout(() => setUploadState(null), 3000);
        return;
      }

      setUploadState({ filename: file.name, status: 'processing', message: 'Ingesting & embedding…' });

      // Poll job status
      let tries = 0;
      const poll = setInterval(async () => {
        tries++;
        try {
          const jr = await fetch(`${API}/documents/job/${data.job_id}`);
          const jd = await jr.json();
          if (jd.status === 'completed') {
            clearInterval(poll);
            setUploadState({ filename: file.name, status: 'completed', message: `Done — ${jd.chunks_processed} chunks indexed` });
            setTimeout(() => { setUploadState(null); fetchDocuments(); }, 2500);
          } else if (jd.status === 'failed') {
            clearInterval(poll);
            setUploadState({ filename: file.name, status: 'failed', message: jd.error_message || 'Ingestion failed' });
            setTimeout(() => setUploadState(null), 4000);
          } else if (tries > 30) {
            clearInterval(poll);
            setUploadState({ filename: file.name, status: 'processing', message: 'Still processing — check back shortly' });
            setTimeout(() => { setUploadState(null); fetchDocuments(); }, 3000);
          }
        } catch { /* keep polling */ }
      }, 2000);
    } catch (err: any) {
      setUploadState({ filename: file.name, status: 'failed', message: err.message });
      setTimeout(() => setUploadState(null), 4000);
    }
  };

  // ── Delete handler ─────────────────────────────────────────────────────
  const handleDelete = async (doc: Document) => {
    if (!confirm(`Delete "${doc.title}"? This cannot be undone.`)) return;
    setOpenMenuId(null);
    try {
      const res = await fetch(`${API}/documents/${doc.id}`, { method: 'DELETE' });
      if (res.status === 204 || res.ok) {
        setDocuments(prev => prev.filter(d => d.id !== doc.id));
        showToast(`"${doc.title}" deleted`, 'success');
      } else {
        throw new Error('Delete failed');
      }
    } catch (err: any) {
      showToast(`Delete error: ${err.message}`, 'error');
    }
  };

  // ── Filtering ──────────────────────────────────────────────────────────
  const filteredDocs = documents.filter(doc => {
    const matchesSearch = doc.title.toLowerCase().includes(searchQuery.toLowerCase()) ||
      doc.tags.some(t => t.toLowerCase().includes(searchQuery.toLowerCase()));
    const matchesSensitivity = sensitivityFilter === 'all' || doc.sensitivity_label === sensitivityFilter;
    return matchesSearch && matchesSensitivity;
  });

  // ── Color helpers ──────────────────────────────────────────────────────
  const getStatusStyle = (status: string): { color: string; bg: string } => ({
    ready:      { color: '#34d399', bg: 'rgba(52,211,153,.12)'  },
    processing: { color: '#fbbf24', bg: 'rgba(251,191,36,.12)'  },
    failed:     { color: '#f87171', bg: 'rgba(248,113,113,.12)' },
    unknown:    { color: '#8892a4', bg: 'rgba(136,146,164,.1)'  },
  }[status] ?? { color: '#8892a4', bg: 'rgba(136,146,164,.1)' });

  const getSensitivityStyle = (label: string): { color: string } => ({
    public:       { color: '#34d399' },
    internal:     { color: '#818cf8' },
    confidential: { color: '#fbbf24' },
    restricted:   { color: '#f87171' },
  }[label] ?? { color: '#8892a4' });

  const fileTypeIcon = (ft: string) => ({ pdf: '📕', xlsx: '📊', docx: '📝', md: '📋', txt: '📄', html: '🌐', yaml: '⚙', yml: '⚙' }[ft] ?? '📄');

  // ── Upload status bar ──────────────────────────────────────────────────
  const UploadBar = uploadState && (
    <motion.div initial={{ opacity: 0, y: -8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -8 }}
      style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '10px 16px', borderRadius: 10, marginBottom: 16,
        background: uploadState.status === 'completed' ? 'rgba(52,211,153,.1)' : uploadState.status === 'failed' ? 'rgba(248,113,113,.1)' : 'rgba(91,91,214,.1)',
        border: `1px solid ${uploadState.status === 'completed' ? 'rgba(52,211,153,.3)' : uploadState.status === 'failed' ? 'rgba(248,113,113,.3)' : 'rgba(91,91,214,.3)'}`,
      }}>
      {uploadState.status === 'uploading' || uploadState.status === 'processing'
        ? <Loader size={16} style={{ color: '#818cf8', animation: 'spin 1s linear infinite' }} />
        : uploadState.status === 'completed'
          ? <CheckCircle size={16} style={{ color: '#34d399' }} />
          : <AlertCircle size={16} style={{ color: '#f87171' }} />}
      <span style={{ fontSize: 13, color: '#e2e8f0', flex: 1 }}>
        <strong>{uploadState.filename}</strong> — {uploadState.message}
      </span>
      <button onClick={() => setUploadState(null)} style={{ background: 'none', border: 'none', cursor: 'pointer', color: '#8892a4', padding: 2 }}><X size={14} /></button>
    </motion.div>
  );

  return (
    <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}
      style={{ padding: '2rem 2.5rem', height: '100%', overflowY: 'auto', fontFamily: "'Plus Jakarta Sans', sans-serif" }}>

      {/* Toast */}
      {toast && (
        <div style={{ position: 'fixed', bottom: 24, left: '50%', transform: 'translateX(-50%)', zIndex: 9999, padding: '10px 20px', borderRadius: 10, background: '#1a2235', border: `1px solid ${toast.type === 'success' ? '#34d39944' : toast.type === 'error' ? '#f8717144' : '#818cf844'}`, color: toast.type === 'success' ? '#34d399' : toast.type === 'error' ? '#f87171' : '#818cf8', fontSize: 13, fontWeight: 500, boxShadow: '0 8px 32px rgba(0,0,0,.4)' }}>
          {toast.msg}
        </div>
      )}

      {/* Header */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: '2.5rem' }}>
        <div>
          <h1 style={{ fontSize: '1.75rem', fontWeight: 700, color: '#e2e8f0', margin: '0 0 6px', letterSpacing: '-.02em' }}>Knowledge Base</h1>
          <p style={{ color: '#8892a4', margin: 0, fontSize: 14 }}>
            {filteredDocs.length} document{filteredDocs.length !== 1 ? 's' : ''} · {filteredDocs.reduce((a, d) => a + d.chunk_count, 0)} total chunks
          </p>
        </div>
        <div style={{ display: 'flex', gap: 10 }}>
          <button onClick={fetchDocuments} style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '9px 16px', background: 'rgba(255,255,255,.04)', border: '1px solid rgba(255,255,255,.1)', borderRadius: 9, fontSize: 13, color: '#8892a4', cursor: 'pointer', fontFamily: 'inherit', transition: 'all .15s' }} onMouseEnter={e => (e.currentTarget.style.color = '#e2e8f0')} onMouseLeave={e => (e.currentTarget.style.color = '#8892a4')}>
            🔄 Refresh
          </button>
          {/* Hidden file input */}
          <input ref={fileInputRef} type="file" accept=".pdf,.docx,.md,.txt,.html,.yaml,.yml" onChange={handleFileChange} style={{ display: 'none' }} />
          <button onClick={() => fileInputRef.current?.click()} style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '9px 18px', background: 'linear-gradient(135deg, #5b5bd6, #818cf8)', border: 'none', borderRadius: 9, fontSize: 13, fontWeight: 600, color: '#fff', cursor: 'pointer', fontFamily: 'inherit', boxShadow: '0 4px 14px rgba(91,91,214,.35)', transition: 'all .15s' }} onMouseEnter={e => (e.currentTarget.style.opacity = '.9')} onMouseLeave={e => (e.currentTarget.style.opacity = '1')}>
            <Upload size={16} /> Upload Document
          </button>
        </div>
      </div>

      {/* Upload progress bar */}
      <AnimatePresence>{UploadBar}</AnimatePresence>

      {/* Search + filter bar */}
      <div style={{ display: 'flex', gap: 12, marginBottom: '1.75rem' }}>
        <div style={{ position: 'relative', flex: 1 }}>
          <Search size={16} style={{ position: 'absolute', left: 14, top: '50%', transform: 'translateY(-50%)', color: '#3d4a5c' }} />
          <input
            value={searchQuery}
            onChange={e => setSearchQuery(e.target.value)}
            placeholder="Search by title or tag…"
            style={{ width: '100%', paddingLeft: 40, paddingRight: 16, paddingTop: 10, paddingBottom: 10, background: '#111827', border: '1px solid rgba(255,255,255,.08)', borderRadius: 9, color: '#e2e8f0', fontSize: 13, fontFamily: 'inherit', outline: 'none', transition: 'border-color .15s', boxSizing: 'border-box' }}
            onFocus={e => (e.target.style.borderColor = 'rgba(91,91,214,.5)')}
            onBlur={e => (e.target.style.borderColor = 'rgba(255,255,255,.08)')}
          />
        </div>
        <select
          value={sensitivityFilter}
          onChange={e => setSensitivityFilter(e.target.value)}
          style={{ padding: '10px 14px', background: '#111827', border: '1px solid rgba(255,255,255,.08)', borderRadius: 9, color: '#e2e8f0', fontSize: 13, fontFamily: 'inherit', outline: 'none', cursor: 'pointer', minWidth: 160 }}
        >
          <option value="all">All Sensitivity</option>
          <option value="public">🟢 Public</option>
          <option value="internal">🔵 Internal</option>
          <option value="confidential">🟡 Confidential</option>
          <option value="restricted">🔴 Restricted</option>
        </select>
      </div>

      {/* Documents grid */}
      {isLoading ? (
        <div style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', height: 200 }}>
          <div style={{ color: '#5b5bd6', display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 12 }}>
            <Loader size={28} style={{ animation: 'spin 1s linear infinite' }} />
            <span style={{ color: '#8892a4', fontSize: 13 }}>Loading documents…</span>
          </div>
        </div>
      ) : filteredDocs.length === 0 ? (
        <div style={{ textAlign: 'center', padding: '4rem 0', color: '#3d4a5c' }}>
          <div style={{ fontSize: 36, marginBottom: 12 }}>📂</div>
          <div style={{ fontSize: 15, color: '#8892a4', marginBottom: 6 }}>No documents found</div>
          <div style={{ fontSize: 13 }}>{searchQuery || sensitivityFilter !== 'all' ? 'Try adjusting your filters' : 'Upload a document to get started'}</div>
        </div>
      ) : (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))', gap: '1.25rem' }}>
          {filteredDocs.map((doc, idx) => {
            const statusStyle = getStatusStyle(doc.status);
            const sensStyle = getSensitivityStyle(doc.sensitivity_label);
            return (
              <motion.div key={doc.id}
                initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: idx * 0.04 }}
                style={{ background: '#0b0f18', border: '1px solid rgba(255,255,255,.07)', borderRadius: 14, padding: '1.1rem 1.2rem', display: 'flex', flexDirection: 'column', position: 'relative', transition: 'all .2s', cursor: 'default' }}
                onMouseEnter={e => { (e.currentTarget as HTMLDivElement).style.borderColor = 'rgba(91,91,214,.35)'; (e.currentTarget as HTMLDivElement).style.transform = 'translateY(-2px)'; }}
                onMouseLeave={e => { (e.currentTarget as HTMLDivElement).style.borderColor = 'rgba(255,255,255,.07)'; (e.currentTarget as HTMLDivElement).style.transform = 'translateY(0)'; }}>

                {/* Top row */}
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: 12 }}>
                  <div style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
                    <span style={{ fontSize: 22 }}>{fileTypeIcon(doc.file_type)}</span>
                    <div>
                      <div style={{ fontSize: 13, fontWeight: 600, color: '#e2e8f0', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', maxWidth: 160 }}>{doc.title}</div>
                      <div style={{ fontSize: 11, color: '#3d4a5c', marginTop: 1 }}>.{doc.file_type.toUpperCase()}</div>
                    </div>
                  </div>

                  {/* Context menu */}
                  <div style={{ position: 'relative' }}>
                    <button onClick={(e) => { e.stopPropagation(); setOpenMenuId(openMenuId === doc.id ? null : doc.id); }} style={{ background: 'none', border: 'none', cursor: 'pointer', color: '#3d4a5c', padding: '4px', borderRadius: 5, transition: 'all .15s' }} onMouseEnter={e => (e.currentTarget.style.color = '#8892a4')} onMouseLeave={e => (e.currentTarget.style.color = '#3d4a5c')}>
                      <MoreVertical size={16} />
                    </button>
                    <AnimatePresence>
                      {openMenuId === doc.id && (
                        <>
                          <div onClick={() => setOpenMenuId(null)} style={{ position: 'fixed', inset: 0, zIndex: 10 }} />
                          <motion.div initial={{ opacity: 0, scale: .95 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0, scale: .95 }} transition={{ duration: .12 }}
                            style={{ position: 'absolute', top: '100%', right: 0, zIndex: 20, background: '#141924', border: '1px solid rgba(255,255,255,.1)', borderRadius: 9, padding: 5, minWidth: 160, boxShadow: '0 12px 32px rgba(0,0,0,.5)' }}>
                            <div onClick={() => { navigator.clipboard.writeText(doc.id); setOpenMenuId(null); showToast('Doc ID copied', 'info'); }} style={{ padding: '7px 12px', borderRadius: 6, cursor: 'pointer', fontSize: 12.5, color: '#e2e8f0', display: 'flex', alignItems: 'center', gap: 8 }} onMouseEnter={e => (e.currentTarget.style.background = 'rgba(255,255,255,.05)')} onMouseLeave={e => (e.currentTarget.style.background = 'transparent')}>
                              📋 Copy ID
                            </div>
                            <div onClick={() => handleDelete(doc)} style={{ padding: '7px 12px', borderRadius: 6, cursor: 'pointer', fontSize: 12.5, color: '#f87171', display: 'flex', alignItems: 'center', gap: 8 }} onMouseEnter={e => (e.currentTarget.style.background = 'rgba(248,113,113,.08)')} onMouseLeave={e => (e.currentTarget.style.background = 'transparent')}>
                              <Trash2 size={13} /> Delete
                            </div>
                          </motion.div>
                        </>
                      )}
                    </AnimatePresence>
                  </div>
                </div>

                {/* Badges */}
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 14 }}>
                  <span style={{ fontSize: 10.5, padding: '2px 8px', borderRadius: 20, fontWeight: 600, background: statusStyle.bg, color: statusStyle.color }}>
                    {doc.status === 'processing' ? '⏳ ' : doc.status === 'ready' ? '● ' : '✗ '}{doc.status}
                  </span>
                  <span style={{ fontSize: 10.5, padding: '2px 8px', borderRadius: 20, fontWeight: 600, background: 'rgba(255,255,255,.04)', color: sensStyle.color }}>
                    🔒 {doc.sensitivity_label}
                  </span>
                  {doc.tags.slice(0, 2).map(tag => (
                    <span key={tag} style={{ fontSize: 10.5, padding: '2px 8px', borderRadius: 20, background: 'rgba(255,255,255,.04)', color: '#8892a4' }}>#{tag}</span>
                  ))}
                </div>

                {/* Footer */}
                <div style={{ marginTop: 'auto', paddingTop: 12, borderTop: '1px solid rgba(255,255,255,.06)', display: 'flex', justifyContent: 'space-between', fontSize: 11.5, color: '#3d4a5c' }}>
                  <span style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
                    <HardDrive size={13} /> {doc.chunk_count} chunks
                  </span>
                  <span style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
                    <Clock size={13} /> {new Date(doc.created_at).toLocaleDateString()}
                  </span>
                </div>
              </motion.div>
            );
          })}
        </div>
      )}

      <style>{`@keyframes spin { from { transform: rotate(0deg) } to { transform: rotate(360deg) } }`}</style>
    </motion.div>
  );
}
