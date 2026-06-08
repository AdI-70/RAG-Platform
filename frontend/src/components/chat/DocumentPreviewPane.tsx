
import { X, FileText, Search } from "lucide-react";
import { motion, AnimatePresence } from "framer-motion";

interface DocumentPreviewPaneProps {
  documentId: string | null;
  sourceText?: string;
  onClose: () => void;
}

export function DocumentPreviewPane({ documentId, sourceText, onClose }: DocumentPreviewPaneProps) {
  return (
    <div className="flex flex-col h-full w-full" style={{ background: "#0f0f0f" }}>
      <header className="flex items-center justify-between p-4 border-b border-white/10">
        <div className="flex items-center gap-2 text-sm font-medium" style={{ color: "#d4d4d4" }}>
          <FileText className="w-4 h-4 text-indigo-400" />
          <span className="truncate max-w-[200px]">
            {documentId ? `Document: ${documentId}` : "Context Browser"}
          </span>
        </div>
        <button 
          onClick={onClose}
          className="p-1 rounded-md text-zinc-500 hover:text-zinc-300 hover:bg-white/5 transition-colors"
        >
          <X className="w-4 h-4" />
        </button>
      </header>

      {/* Toolbar */}
      <div className="p-2 border-b border-white/5 flex gap-2 bg-[#141414]">
        <div className="relative flex-1">
          <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-zinc-500" />
          <input 
            type="text" 
            placeholder="Search document..." 
            className="w-full pl-9 pr-3 py-1.5 text-sm bg-black/40 border border-white/10 rounded-md focus:outline-none focus:ring-1 focus:ring-indigo-500/50 transition-all text-zinc-300"
          />
        </div>
      </div>

      <div className="flex-1 p-6 overflow-y-auto">
        <AnimatePresence mode="wait">
          {!documentId ? (
            <motion.div 
              key="empty"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              className="flex flex-col items-center justify-center h-full text-zinc-500 space-y-4 pt-20"
            >
              <FileText className="w-12 h-12 opacity-20" />
              <p className="text-sm">Select a citation to preview the document source.</p>
            </motion.div>
          ) : (
            <motion.div 
              key="content"
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              className="prose prose-sm prose-invert max-w-none"
            >
              <h2 className="text-lg font-semibold text-zinc-200 border-b border-white/10 pb-2 mb-4">{documentId}</h2>
              <p className="text-zinc-400 leading-relaxed">
                This is the preview of the highlighted context chunk from the vector database.
                The interface highlights the exact passage the AI referenced.
              </p>
              {sourceText && (
                <div className="mt-4 p-4 rounded-lg bg-indigo-500/10 border border-indigo-500/20">
                  <mark className="bg-transparent text-indigo-200">
                    "{sourceText}"
                  </mark>
                </div>
              )}
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </div>
  );
}
