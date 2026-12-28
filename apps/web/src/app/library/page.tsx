"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  ArrowUpRight,
  BookOpen,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  RefreshCw,
  Upload,
} from "lucide-react";
import { apiFetch, BffClientError } from "@/lib/api/client";
import type {
  ChapterOut,
  DocOut,
  MarkReadResponse,
  UploadResponse,
} from "@/lib/api/types";
import {
  EmptyState,
  ErrorState,
  LoadingState,
  PageHeader,
} from "@/components/ui/state-panels";

export default function LibraryPage(): React.JSX.Element {
  const [docs, setDocs] = useState<DocOut[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [expandedDocId, setExpandedDocId] = useState<number | null>(null);
  const [chaptersByDoc, setChaptersByDoc] = useState<Record<number, ChapterOut[]>>({});
  const [chaptersLoading, setChaptersLoading] = useState<number | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadMsg, setUploadMsg] = useState<{ ok: boolean; text: string } | null>(null);

  const loadDocs = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await apiFetch<DocOut[]>("/api/library/docs");
      setDocs(Array.isArray(data) ? data : []);
    } catch (err) {
      setError(
        err instanceof BffClientError
          ? err.detail
          : "Failed to load library documents."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadDocs();
  }, [loadDocs]);

  const toggleDoc = async (docId: number) => {
    if (expandedDocId === docId) {
      setExpandedDocId(null);
      return;
    }
    setExpandedDocId(docId);
    if (chaptersByDoc[docId]) return;
    setChaptersLoading(docId);
    try {
      const chs = await apiFetch<ChapterOut[]>(`/api/library/docs/${docId}/chapters`);
      setChaptersByDoc((prev) => ({ ...prev, [docId]: Array.isArray(chs) ? chs : [] }));
    } catch (err) {
      setError(
        err instanceof BffClientError ? err.detail : "Failed to load chapters."
      );
    } finally {
      setChaptersLoading(null);
    }
  };

  const markChapterRead = async (docId: number, chapterId: number) => {
    try {
      await apiFetch<MarkReadResponse>(`/api/library/chapters/${chapterId}/read`, {
        method: "POST",
      });
      setChaptersByDoc((prev) => ({
        ...prev,
        [docId]: (prev[docId] ?? []).map((c) =>
          c.id === chapterId ? { ...c, read: true } : c
        ),
      }));
    } catch (err) {
      setError(
        err instanceof BffClientError ? err.detail : "Failed to mark chapter read."
      );
    }
  };

  const handleFileUpload = async (file: File | null) => {
    if (!file || uploading) return;
    if (file.size === 0) {
      setUploadMsg({ ok: false, text: "File is empty." });
      return;
    }
    if (file.size > 300 * 1024 * 1024) {
      setUploadMsg({ ok: false, text: "File exceeds 300 MB upload limit." });
      return;
    }
    setUploading(true);
    setUploadMsg(null);
    try {
      const res = await apiFetch<UploadResponse>("/api/library/uploads", {
        method: "POST",
        headers: {
          "Content-Type": "application/octet-stream",
          "X-TR-Filename": encodeURIComponent(file.name || "upload.pdf"),
        },
        rawBody: file,
      });
      const savedName = res.name || file.name;
      setUploadMsg({
        ok: true,
        text: `Uploaded ${savedName} into intake queue for ClamAV & sandboxed parsing.`,
      });
      void loadDocs();
    } catch (err) {
      setUploadMsg({
        ok: false,
        text:
          err instanceof BffClientError
            ? err.detail
            : "Upload failed. Check file type and size limits.",
      });
    } finally {
      setUploading(false);
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Library"
        subtitle="Textbooks, notes, lectures, and sandboxed file uploads."
        actions={
          <button
            type="button"
            onClick={() => void loadDocs()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 font-mono text-xs text-zinc-300 hover:border-zinc-700"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        }
      />

      {/* Upload Box */}
      <section className="obsidian-panel p-4 space-y-3">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="text-sm font-semibold text-zinc-100">Upload to Intake</h2>
            <p className="text-xs text-zinc-400">
              Files are uploaded via BFF to the intake folder, scanned by ClamAV, and parsed offline (max 300 MB).
            </p>
          </div>
          <label className="inline-flex cursor-pointer items-center gap-2 self-start rounded-lg bg-emerald-500 px-4 py-2 text-xs font-semibold text-zinc-950 hover:bg-emerald-400 sm:self-center">
            <Upload className="h-3.5 w-3.5" />
            <span>{uploading ? "Uploading..." : "Choose File"}</span>
            <input
              type="file"
              aria-label="Add file"
              accept=".pdf,.docx,.epub,.mp4,.mp3,.txt"
              disabled={uploading}
              onChange={(e) => {
                const f = e.target.files?.[0] ?? null;
                void handleFileUpload(f);
                e.currentTarget.value = "";
              }}
              className="sr-only"
            />
          </label>
        </div>
        {uploadMsg && (
          <p
            role={uploadMsg.ok ? "status" : "alert"}
            className={
              uploadMsg.ok
                ? "rounded-lg border border-emerald-500/30 bg-emerald-950/30 px-3 py-2 text-xs text-emerald-300"
                : "rounded-lg border border-rose-500/30 bg-rose-950/30 px-3 py-2 text-xs text-rose-300"
            }
          >
            {uploadMsg.text}
          </p>
        )}
      </section>

      {error && <ErrorState message={error} onRetry={() => void loadDocs()} />}

      {loading ? (
        <LoadingState label="Loading library documents..." />
      ) : docs.length === 0 ? (
        <EmptyState
          title="Library is empty"
          description="Upload a PDF, EPUB, DOCX, Markdown, audio, or video file above to begin indexing."
        />
      ) : (
        <div className="space-y-3">
          {docs.map((doc) => {
            const isOpen = expandedDocId === doc.id;
            const chapters = chaptersByDoc[doc.id] ?? [];
            return (
              <article key={doc.id} className="obsidian-panel overflow-hidden">
                <div className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between">
                  <div className="min-w-0 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <BookOpen className="h-4 w-4 shrink-0 text-emerald-400" />
                      <h3 className="break-words text-sm font-semibold text-zinc-100">
                        {doc.title}
                      </h3>
                      <span className="rounded border border-zinc-700 bg-zinc-900 px-1.5 py-0.5 font-mono text-[10px] uppercase text-zinc-400">
                        {doc.kind}
                      </span>
                      <span className="rounded border border-zinc-800 bg-zinc-950 px-1.5 py-0.5 font-mono text-[10px] text-zinc-400">
                        {doc.status}
                      </span>
                      {doc.flagged && (
                        <span className="inline-flex items-center gap-1 rounded border border-amber-500/30 bg-amber-950/40 px-1.5 py-0.5 font-mono text-[10px] text-amber-300">
                          <AlertTriangle className="h-3 w-3" />
                          Flagged
                        </span>
                      )}
                    </div>
                    <div className="font-mono text-xs text-zinc-400">
                      {doc.n_chapters} chapters · Trust: {doc.trust}
                      {doc.ready_at
                        ? ` · Ready ${new Date(doc.ready_at).toLocaleDateString()}`
                        : ""}
                    </div>
                  </div>

                  <div className="flex shrink-0 flex-wrap items-center gap-2">
                    <Link
                      href={`/ask?q=${encodeURIComponent(
                        `Summarize key ideas from ${doc.title}`
                      )}`}
                      className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/30 bg-indigo-950/40 px-2.5 py-1.5 font-mono text-xs text-indigo-300 hover:bg-indigo-900/40"
                    >
                      Ask this book
                      <ArrowUpRight className="h-3.5 w-3.5" />
                    </Link>
                    <button
                      type="button"
                      onClick={() => void toggleDoc(doc.id)}
                      className="inline-flex items-center gap-1 rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 font-mono text-xs text-zinc-300 hover:border-zinc-700"
                    >
                      Chapters
                      {isOpen ? (
                        <ChevronUp className="h-3.5 w-3.5" />
                      ) : (
                        <ChevronDown className="h-3.5 w-3.5" />
                      )}
                    </button>
                  </div>
                </div>

                {isOpen && (
                  <div className="border-t border-zinc-800 bg-zinc-950/60 p-4">
                    {chaptersLoading === doc.id ? (
                      <LoadingState label="Loading chapters..." />
                    ) : chapters.length === 0 ? (
                      <p className="text-xs text-zinc-400">
                        No chapters indexed for this document yet.
                      </p>
                    ) : (
                      <ul className="divide-y divide-zinc-800/70">
                        {chapters.map((ch) => (
                          <li
                            key={ch.id}
                            className="flex flex-col gap-2 py-2.5 sm:flex-row sm:items-center sm:justify-between"
                          >
                            <div className="min-w-0">
                              <div className="break-words text-sm text-zinc-200">
                                <span className="mr-2 font-mono text-xs text-zinc-400">
                                  {ch.ordinal}.
                                </span>
                                {ch.title}
                              </div>
                              <div className="mt-0.5 font-mono text-[11px] text-zinc-400">
                                {ch.pages ? `Pages ${ch.pages}` : "No page range"}
                                {ch.has_summary ? " · Summarized" : ""}
                              </div>
                            </div>
                            <button
                              type="button"
                              disabled={ch.read}
                              onClick={() => void markChapterRead(doc.id, ch.id)}
                              className={
                                ch.read
                                  ? "inline-flex shrink-0 items-center gap-1 rounded-lg border border-emerald-500/30 bg-emerald-950/30 px-2.5 py-1 font-mono text-xs text-emerald-400"
                                  : "inline-flex shrink-0 items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-900 px-2.5 py-1 font-mono text-xs text-zinc-300 hover:border-emerald-500/50"
                              }
                            >
                              <CheckCircle2 className="h-3.5 w-3.5" />
                              {ch.read ? "Read" : "Mark read"}
                            </button>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
}
