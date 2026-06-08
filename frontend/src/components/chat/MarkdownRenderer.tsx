import React from "react";
import ReactMarkdown from "react-markdown";
import rehypeHighlight from "rehype-highlight";
import "highlight.js/styles/github-dark.css";
import { CitationHoverCard } from "./CitationHoverCard";

interface MarkdownRendererProps {
  content: string;
  sources?: any[];
  onCitationClick: (docId: string, source: any) => void;
}

export function MarkdownRenderer({ content, sources, onCitationClick }: MarkdownRendererProps) {
  
  // Custom paragraph renderer that looks for [1], [2], etc.
  const renderParagraph = ({ node, children, ...props }: any) => {
    if (!sources || sources.length === 0) {
      return <p {...props} style={{ margin: "10px 0", lineHeight: 1.7 }}>{children}</p>;
    }

    const newChildren = React.Children.toArray(children).map((child) => {
      if (typeof child === "string") {
        const parts = child.split(/\[(\d+)\]/g);
        if (parts.length === 1) return child;
        
        return parts.map((part, i) => {
          if (i % 2 === 0) return <React.Fragment key={i}>{part}</React.Fragment>;
          
          const index = parseInt(part, 10);
          const sourceIndex = index - 1;
          const source = sources[sourceIndex];
          
          if (!source) return <React.Fragment key={i}>[{part}]</React.Fragment>;
          
          return (
            <CitationHoverCard 
              key={i}
              index={index}
              documentId={source.title}
              documentName={source.title}
              page={source.page}
              sourceText={source.chunk}
              sourceObj={source}
              onClickCitation={onCitationClick}
            />
          );
        });
      }
      return child;
    });

    return <p {...props} style={{ margin: "10px 0", lineHeight: 1.7 }}>{newChildren}</p>;
  };

  return (
    <div className="prose prose-sm prose-invert max-w-none prose-p:leading-relaxed prose-pre:bg-[#1a1a1a] prose-pre:border prose-pre:border-[#2a2a2a]">
      <ReactMarkdown 
        rehypePlugins={[rehypeHighlight]}
        components={{
          p: renderParagraph,
          strong: ({node, ...props}) => <strong {...props} style={{ fontWeight: 600, color: "#d4d4d4" }} />
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
}
