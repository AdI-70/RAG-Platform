
import * as Dialog from "@radix-ui/react-dialog";
import { X, Settings as SettingsIcon } from "lucide-react";

interface SettingsModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function SettingsModal({ open, onOpenChange }: SettingsModalProps) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 bg-black/60 backdrop-blur-sm z-50 transition-opacity duration-200 data-[state=closed]:opacity-0 data-[state=open]:opacity-100" />
        <Dialog.Content 
          className="fixed left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 w-full max-w-md bg-[#161616] border border-white/10 rounded-xl p-6 shadow-2xl z-50 duration-200 data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 data-[state=closed]:zoom-out-95 data-[state=open]:zoom-in-95 data-[state=closed]:slide-out-to-left-1/2 data-[state=closed]:slide-out-to-top-[48%] data-[state=open]:slide-in-from-left-1/2 data-[state=open]:slide-in-from-top-[48%]"
        >
          <div className="flex items-center justify-between mb-6">
            <Dialog.Title className="text-lg font-semibold text-zinc-100 flex items-center gap-2">
              <SettingsIcon className="w-5 h-5 text-indigo-400" />
              Settings
            </Dialog.Title>
            <Dialog.Close asChild>
              <button className="text-zinc-500 hover:text-zinc-300 transition-colors p-1 rounded-md hover:bg-white/5">
                <X className="w-4 h-4" />
              </button>
            </Dialog.Close>
          </div>

          <div className="space-y-6">
            <div className="space-y-2">
              <label className="text-sm font-medium text-zinc-300">OpenAI API Key</label>
              <input 
                type="password" 
                placeholder="sk-..." 
                className="w-full bg-black/40 border border-white/10 rounded-md px-3 py-2 text-sm text-zinc-300 focus:outline-none focus:ring-1 focus:ring-indigo-500/50 transition-all"
              />
            </div>
            
            <div className="space-y-2">
              <label className="text-sm font-medium text-zinc-300">Theme</label>
              <div className="grid grid-cols-2 gap-2">
                <button className="py-2 border border-indigo-500/50 bg-indigo-500/10 rounded-md text-sm text-indigo-300 font-medium transition-colors">
                  Dark
                </button>
                <button className="py-2 border border-white/10 hover:border-white/20 bg-black/40 rounded-md text-sm text-zinc-400 font-medium transition-colors">
                  Light
                </button>
              </div>
            </div>
          </div>

          <div className="mt-8 flex justify-end">
            <Dialog.Close asChild>
              <button className="bg-indigo-600 hover:bg-indigo-500 text-white px-4 py-2 rounded-md text-sm font-medium transition-colors">
                Save Changes
              </button>
            </Dialog.Close>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
