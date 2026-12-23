import React, { useState } from 'react';
import { ChevronDown, ChevronRight, FileText } from 'lucide-react';
import { RagSourceCitation } from '../api/opensolen';

interface SourceCitationsPillsProps {
  sources?: RagSourceCitation[];
  isDark: boolean;
}

function formatPages(pages: number[]): string {
  if (!pages || pages.length === 0) return '';
  if (pages.length === 1) return `p. ${pages[0]}`;
  return `p. ${pages.join(', ')}`;
}

export const SourceCitationsPills: React.FC<SourceCitationsPillsProps> = ({
  sources,
  isDark,
}) => {
  const [expanded, setExpanded] = useState(false);

  if (!sources || sources.length === 0) return null;

  return (
    <div className="mt-3">
      <button
        type="button"
        onClick={() => setExpanded((prev) => !prev)}
        className={`inline-flex items-center gap-1.5 text-[11px] font-medium px-2.5 py-1 rounded-full border transition-colors ${
          isDark
            ? 'bg-indigo-500/10 hover:bg-indigo-500/15 border-indigo-500/25 text-indigo-300'
            : 'bg-indigo-50 hover:bg-indigo-100/80 border-indigo-200 text-indigo-700'
        }`}
      >
        <FileText className="w-3 h-3" />
        <span>
          {sources.length === 1
            ? '1 document source'
            : `${sources.length} document sources`}
        </span>
        {expanded ? (
          <ChevronDown className="w-3 h-3 opacity-70" />
        ) : (
          <ChevronRight className="w-3 h-3 opacity-70 rtl:-scale-x-100" />
        )}
      </button>

      {expanded && (
        <div className="mt-2 flex flex-wrap gap-1.5 animate-fadeIn">
          {sources.map((src) => {
            const pageLabel = formatPages(src.pages);
            return (
              <span
                key={src.source_id}
                className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-[11px] border ${
                  isDark
                    ? 'bg-white/[0.04] border-white/[0.08] text-zinc-300'
                    : 'bg-slate-100 border-slate-200 text-slate-700'
                }`}
                title={`${src.display_name} (${src.chunks} chunk${src.chunks === 1 ? '' : 's'} retrieved)`}
              >
                <FileText className="w-3 h-3 text-indigo-400 shrink-0" />
                <span className="font-medium max-w-[200px] truncate">
                  {src.display_name}
                </span>
                {pageLabel && (
                  <span className={isDark ? 'text-zinc-500' : 'text-slate-500'}>
                    · {pageLabel}
                  </span>
                )}
              </span>
            );
          })}
        </div>
      )}
    </div>
  );
};
