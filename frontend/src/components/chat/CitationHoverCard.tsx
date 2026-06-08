import * as HoverCard from "@radix-ui/react-hover-card";
import { FileText, ExternalLink } from "lucide-react";

interface CitationHoverCardProps {
  index: number;
  sourceText: string;
  documentName: string;
  documentId: string;
  page: number;
  onClickCitation: (docId: string, source: any) => void;
  sourceObj: any;
}

export function CitationHoverCard({
  index,
  sourceText,
  documentName,
  documentId,
  page,
  onClickCitation,
  sourceObj
}: CitationHoverCardProps) {
  return (
    <HoverCard.Root openDelay={200} closeDelay={100}>
      <HoverCard.Trigger asChild>
        <sup 
          className="cursor-pointer font-semibold px-0.5"
          style={{ color: "#818cf8", transition: "color 0.2s", fontSize: "0.75em" }}
          onClick={() => onClickCitation(documentId, sourceObj)}
          onMouseEnter={(e) => (e.currentTarget.style.textDecoration = "underline")}
          onMouseLeave={(e) => (e.currentTarget.style.textDecoration = "none")}
        >
          [{index}]
        </sup>
      </HoverCard.Trigger>
      <HoverCard.Portal>
        <HoverCard.Content 
          className="w-80 shadow-xl rounded-xl p-3"
          style={{ 
            backgroundColor: "rgba(22, 22, 22, 0.95)",
            backdropFilter: "blur(12px)",
            border: "1px solid #2a2a2a",
            zIndex: 50,
          }}
          align="start"
          side="top"
          sideOffset={5}
        >
          <div className="flex flex-col space-y-2">
            <div className="flex items-center justify-between border-b pb-2" style={{ borderColor: "rgba(255,255,255,0.1)" }}>
              <div className="flex items-center gap-1.5 text-xs font-medium" style={{ color: "#a3a3a3" }}>
                <FileText className="w-3.5 h-3.5" />
                <span className="truncate max-w-[180px]">{documentName} · p.{page}</span>
              </div>
              <ExternalLink className="w-3.5 h-3.5" style={{ color: "#737373" }} />
            </div>
            <p className="text-sm leading-relaxed line-clamp-4 italic" style={{ color: "#d4d4d4" }}>
              "{sourceText}"
            </p>
          </div>
        </HoverCard.Content>
      </HoverCard.Portal>
    </HoverCard.Root>
  );
}
