
import * as Accordion from "@radix-ui/react-accordion";
import { ChevronDown, FileText } from "lucide-react";

interface ViewSourcesAccordionProps {
  sources: any[];
  onCitationClick: (docId: string, source: any) => void;
}

export function ViewSourcesAccordion({ sources, onCitationClick }: ViewSourcesAccordionProps) {
  if (!sources || sources.length === 0) return null;

  return (
    <Accordion.Root type="single" collapsible className="mt-4 w-full">
      <Accordion.Item value="sources" className="border border-white/10 rounded-lg overflow-hidden bg-[#161616]">
        <Accordion.Header className="flex">
          <Accordion.Trigger className="flex flex-1 items-center justify-between py-3 px-4 text-xs font-medium transition-all hover:bg-white/5 text-zinc-400 [&[data-state=open]>svg]:rotate-180 group">
            <span className="flex items-center gap-2">
              <FileText className="w-4 h-4 text-zinc-500" />
              View {sources.length} {sources.length === 1 ? 'Source' : 'Sources'}
            </span>
            <ChevronDown className="h-4 w-4 shrink-0 transition-transform duration-200" />
          </Accordion.Trigger>
        </Accordion.Header>
        <Accordion.Content className="overflow-hidden text-sm data-[state=closed]:animate-accordion-up data-[state=open]:animate-accordion-down">
          <div className="p-4 border-t border-white/10 flex flex-col gap-3">
            {sources.map((source, idx) => (
              <div 
                key={idx} 
                className="group flex flex-col gap-1.5 p-3 rounded-md bg-black/20 border border-white/5 hover:border-indigo-500/30 cursor-pointer transition-colors"
                onClick={() => onCitationClick(source.title, source)}
              >
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-zinc-300 flex items-center gap-1.5">
                    <span className="text-indigo-400">[{idx + 1}]</span> {source.title} · p.{source.page}
                  </span>
                </div>
                <p className="text-xs text-zinc-500 italic line-clamp-2 group-hover:text-zinc-400 transition-colors">
                  "{source.chunk}"
                </p>
              </div>
            ))}
          </div>
        </Accordion.Content>
      </Accordion.Item>
    </Accordion.Root>
  );
}
