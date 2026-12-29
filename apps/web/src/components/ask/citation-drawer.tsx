"use client";

import React, { useEffect, useState } from "react";
import { Check, Copy, FileText, ShieldAlert, ShieldCheck, X } from "lucide-react";

export interface CitationInfo {
  id: string;
  number?: number;
  source_id?: string;
  source_title: string;
  doc_path?: string;
  heading?: string;
  page_number?: number;
  timestamp_s?: number;
  excerpt?: string;
  verified?: boolean;
  score?: number;
  doc_kind?: string;
}

export interface CitationDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  citation: CitationInfo | null;
  allCitations?: CitationInfo[];
  onSelectCitation?: (citation: CitationInfo) => void;
  onAskFollowUp?: (topic: string) => void;
}

export function CitationDrawer({
  isOpen,
  onClose,
  citation,
  allCitations = [],
  onSelectCitation,
  onAskFollowUp,
}: CitationDrawerProps): React.JSX.Element | null {
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen || !citation) return null;

  const badgeId = citation.id.startsWith("C") ? citation.id : `C${citation.id}`;

  const handleCopy = async () => {
    const text = citation.excerpt || `${citation.source_title} (${citation.doc_path ?? ""})`;
    try {
      await navigator.clipboard?.writeText(text);
    } catch {
      // Clipboard may be unavailable
    }
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1800);
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="citation-drawer-title"
      className="fixed inset-0 z-50 flex justify-end"
    >
      <div
        className="fixed inset-0 bg-slate-950/80 backdrop-blur-md"
        onClick={onClose}
        aria-hidden="true"
      />
      <div className="relative z-10 flex h-full w-full max-w-md flex-col border-l border-slate-700/70 bg-[#070d1c]/95 text-slate-100 shadow-2xl backdrop-blur-xl">
        <div className="flex items-center justify-between border-b border-zinc-800 px-5 py-4">
          <div className="flex items-center gap-2.5">
            <span className="rounded border border-emerald-800 bg-emerald-950 px-2 py-0.5 font-mono text-xs font-semibold text-emerald-400">
              [{badgeId}]
            </span>
            <h2
              id="citation-drawer-title"
              className="font-mono text-sm font-semibold uppercase tracking-wide text-zinc-100"
            >
              Source Citation
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close citation drawer"
            className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-5 overflow-y-auto px-5 py-5">
          <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4">
            <div className="flex items-center gap-1.5 font-mono text-xs uppercase text-indigo-400">
              <FileText className="h-3.5 w-3.5" />
              <span>Document</span>
            </div>
            <h3 className="mt-1.5 break-words text-base font-semibold text-zinc-100">
              {citation.source_title}
            </h3>
            {citation.heading && (
              <p className="mt-1 break-words font-mono text-xs text-zinc-400">
                Heading: {citation.heading}
              </p>
            )}
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 font-mono text-xs">
            {citation.doc_path && (
              <div className="rounded-md border border-zinc-800 bg-zinc-950 p-3">
                <span className="block text-[10px] uppercase text-zinc-500">
                  Vault Path
                </span>
                <span className="mt-1 block break-all text-zinc-300">
                  {citation.doc_path}
                </span>
              </div>
            )}

            <div className="rounded-md border border-zinc-800 bg-zinc-950 p-3">
              <span className="block text-[10px] uppercase text-zinc-500">
                Verification
              </span>
              <div className="mt-1">
                {citation.verified === true ? (
                  <span className="inline-flex items-center gap-1 text-emerald-400">
                    <ShieldCheck className="h-3.5 w-3.5" />
                    Verified
                  </span>
                ) : citation.verified === false ? (
                  <span className="inline-flex items-center gap-1 text-amber-400">
                    <ShieldAlert className="h-3.5 w-3.5" />
                    Unverified
                  </span>
                ) : (
                  <span className="text-zinc-400">Unknown</span>
                )}
              </div>
            </div>
          </div>

          {citation.excerpt && (
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <span className="font-mono text-xs uppercase text-zinc-400">
                  Excerpt
                </span>
                <button
                  type="button"
                  onClick={() => void handleCopy()}
                  className="inline-flex items-center gap-1 font-mono text-xs text-zinc-400 hover:text-emerald-400"
                >
                  {copied ? (
                    <>
                      <Check className="h-3.5 w-3.5 text-emerald-400" />
                      Copied
                    </>
                  ) : (
                    <>
                      <Copy className="h-3.5 w-3.5" />
                      Copy
                    </>
                  )}
                </button>
              </div>
              <p className="whitespace-pre-wrap break-words rounded-lg border border-zinc-800 border-l-4 border-l-emerald-500 bg-zinc-900/80 p-3.5 text-sm text-zinc-200">
                {citation.excerpt}
              </p>
            </div>
          )}

          {allCitations.length > 1 && (
            <div className="space-y-2 border-t border-zinc-800 pt-4">
              <span className="block font-mono text-xs uppercase text-zinc-500">
                Citations in this answer ({allCitations.length})
              </span>
              <div className="flex flex-wrap gap-2">
                {allCitations.map((c) => {
                  const active = c.id === citation.id;
                  const lbl = c.id.startsWith("C") ? c.id : `C${c.id}`;
                  return (
                    <button
                      key={c.id}
                      type="button"
                      onClick={() => onSelectCitation?.(c)}
                      className={
                        active
                          ? "rounded border border-emerald-500 bg-emerald-950/70 px-2.5 py-1 font-mono text-xs text-emerald-300"
                          : "rounded border border-zinc-800 bg-zinc-900 px-2.5 py-1 font-mono text-xs text-zinc-400 hover:text-zinc-200"
                      }
                    >
                      [{lbl}] {c.source_title}
                    </button>
                  );
                })}
              </div>
            </div>
          )}
        </div>

        <div className="flex items-center justify-between gap-2 border-t border-zinc-800 px-5 py-3.5">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-zinc-800 px-3.5 py-2 font-mono text-xs text-zinc-300 hover:bg-zinc-900"
          >
            Close
          </button>
          {onAskFollowUp && (
            <button
              type="button"
              onClick={() => {
                onAskFollowUp(`Explain more from ${citation.source_title}`);
                onClose();
              }}
              className="rounded-lg bg-indigo-600 px-3.5 py-2 font-mono text-xs font-medium text-white hover:bg-indigo-500"
            >
              Ask Follow-Up
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
