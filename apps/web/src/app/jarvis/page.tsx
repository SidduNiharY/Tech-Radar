"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  CheckCircle2,
  Clock,
  Mic,
  Play,
  RefreshCw,
  RotateCcw,
  Send,
  ShieldCheck,
  Square,
  Terminal,
} from "lucide-react";
import { apiFetch, BffClientError } from "@/lib/api/client";
import {
  normalizeTicketResponse,
  type JarvisConfirmOut,
  type JarvisDevice,
  type JarvisGreetingOut,
  type JarvisSessionOut,
  type JarvisTurnReply,
  type JarvisWriteOut,
  type NormalizedTicket,
  type TicketResponse,
} from "@/lib/api/types";
import {
  OfflineWakeWordEngine,
  type WakeWordEngineStatus,
} from "@/lib/wakeword";
import { Orb, type OrbState } from "@/components/orb";
import {
  ListeningLight,
  type ListeningState,
} from "@/components/jarvis/listening-light";
import { WakeToggle } from "@/components/jarvis/wake-toggle";
import { MuteSwitch } from "@/components/jarvis/mute-switch";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import {
  EmptyState,
  ErrorState,
  PageHeader,
} from "@/components/ui/state-panels";

interface TranscriptEntry {
  id: string;
  role: "me" | "jarvis";
  text: string;
  at: string;
  action?: string | null;
  pendingSlow?: boolean;
}

interface ActiveVoiceTicket {
  ticketId: number;
  ticketToken: string;
  action: string;
  expiresAtMs: number;
}

const SLOW_POLL_INTERVAL_MS = 2000;
const SLOW_POLL_MAX_MS = 60_000;

export default function JarvisPage(): React.JSX.Element {
  const [device, setDevice] = useState<JarvisDevice>("mac");
  const [sessionId, setSessionId] = useState<number | null>(null);
  const [orbState, setOrbState] = useState<OrbState>("idle");
  const [listeningState, setListeningState] = useState<ListeningState>("off");
  const [wakeEnabled, setWakeEnabled] = useState(false);
  const [wakeEngineStatus, setWakeEngineStatus] =
    useState<WakeWordEngineStatus>("idle");
  const [wakeFallbackNote, setWakeFallbackNote] = useState<string | null>(null);
  const [isMuted, setIsMuted] = useState(false);

  const [transcriptInput, setTranscriptInput] = useState("");
  const [turns, setTurns] = useState<TranscriptEntry[]>([]);
  const [greeting, setGreeting] = useState<JarvisGreetingOut | null>(null);
  const [awaiting, setAwaiting] = useState<JarvisWriteOut[]>([]);
  const [recentChanges, setRecentChanges] = useState<JarvisWriteOut[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const [voiceTicket, setVoiceTicket] = useState<ActiveVoiceTicket | null>(null);
  const [voiceTicketLeft, setVoiceTicketLeft] = useState(0);
  const [webTicketDialog, setWebTicketDialog] = useState<{
    ticket: NormalizedTicket;
    title: string;
    confirmLabel: string;
    destructive: boolean;
  } | null>(null);

  const detectorRef = useRef<OfflineWakeWordEngine | null>(null);
  const slowPollTimerRef = useRef<number | null>(null);

  const loadWrites = useCallback(async () => {
    try {
      const [awaitingRes, recentRes] = await Promise.all([
        apiFetch<JarvisWriteOut[]>("/api/jarvis/awaiting"),
        apiFetch<JarvisWriteOut[]>("/api/jarvis/recent-changes"),
      ]);
      setAwaiting(Array.isArray(awaitingRes) ? awaitingRes : []);
      setRecentChanges(Array.isArray(recentRes) ? recentRes : []);
    } catch {
      // Keep lists honest if API is unreachable; error banner handled on explicit actions
    }
  }, []);

  useEffect(() => {
    void loadWrites();
  }, [loadWrites]);

  // Initialize offline same-origin ('self') ONNX wake-word engine and clean up tracks on unmount.
  useEffect(() => {
    const engine = new OfflineWakeWordEngine({
      onListeningStateChange: (next) => setListeningState(next),
      onStatusChange: (status) => setWakeEngineStatus(status),
      onFallback: (reason) => setWakeFallbackNote(reason),
      onWake: () => setOrbState("listening"),
    });
    detectorRef.current = engine;
    return () => {
      engine.stop();
      if (slowPollTimerRef.current !== null) {
        window.clearTimeout(slowPollTimerRef.current);
      }
    };
  }, []);

  // Live countdown for 10s voice confirmation ticket window.
  useEffect(() => {
    if (!voiceTicket) {
      setVoiceTicketLeft(0);
      detectorRef.current?.resume();
      return;
    }
    detectorRef.current?.pause();
    const update = () => {
      const left = Math.max(
        0,
        Math.ceil((voiceTicket.expiresAtMs - Date.now()) / 1000)
      );
      setVoiceTicketLeft(left);
      if (left === 0) {
        setVoiceTicket(null);
      }
    };
    update();
    const id = window.setInterval(update, 250);
    return () => window.clearInterval(id);
  }, [voiceTicket]);

  const stopSlowPoll = () => {
    if (slowPollTimerRef.current !== null) {
      window.clearTimeout(slowPollTimerRef.current);
      slowPollTimerRef.current = null;
    }
  };

  const handleWakeToggle = useCallback(
    async (nextEnabled: boolean) => {
      setWakeEnabled(nextEnabled);
      setWakeFallbackNote(null);
      const engine = detectorRef.current;
      if (!engine) return;
      if (!nextEnabled || isMuted) {
        engine.stop();
        return;
      }
      if (typeof navigator !== "undefined" && navigator.mediaDevices?.getUserMedia) {
        try {
          const stream = await navigator.mediaDevices.getUserMedia({
            audio: {
              echoCancellation: true,
              noiseSuppression: true,
              autoGainControl: true,
            },
          });
          await engine.start(stream);
        } catch {
          setListeningState("off");
          setStatusMsg("Microphone permission unavailable for local wake detection.");
        }
      } else {
        setListeningState("wake");
      }
    },
    [isMuted]
  );

  const handleMuteToggle = () => {
    const nextMuted = !isMuted;
    setIsMuted(nextMuted);
    if (nextMuted) {
      detectorRef.current?.stop();
      setListeningState("off");
      setOrbState("idle");
    } else if (wakeEnabled) {
      void handleWakeToggle(true);
    }
  };

  const startSession = async (): Promise<number | null> => {
    setError(null);
    setStatusMsg(null);
    try {
      const res = await apiFetch<JarvisSessionOut>("/api/jarvis/sessions", {
        method: "POST",
        body: { device },
      });
      setSessionId(res.session_id);
      setStatusMsg(`Session #${res.session_id} started (${device}).`);
      return res.session_id;
    } catch (err) {
      if (err instanceof BffClientError && err.status === 409) {
        setError("Jarvis is already talking on another device.");
      } else if (
        err instanceof BffClientError &&
        (err.status === 503 || err.status === 504)
      ) {
        setError(
          "The server is off or in Windows right now, so Jarvis isn't available."
        );
      } else {
        setError(
          err instanceof BffClientError
            ? err.detail
            : "Failed to start Jarvis session."
        );
      }
      return null;
    }
  };

  const endSession = async () => {
    if (!sessionId) return;
    stopSlowPoll();
    setError(null);
    try {
      await apiFetch(`/api/jarvis/sessions/${sessionId}/end`, {
        method: "POST",
      });
      setStatusMsg(`Session #${sessionId} ended.`);
      setSessionId(null);
      setVoiceTicket(null);
      setOrbState("idle");
    } catch (err) {
      setError(
        err instanceof BffClientError
          ? err.detail
          : "Failed to end Jarvis session."
      );
    }
  };

  const fetchGreeting = async () => {
    setError(null);
    setStatusMsg(null);
    try {
      const res = await apiFetch<JarvisGreetingOut | null>("/api/jarvis/greeting", {
        method: "POST",
        body: { device },
      });
      if (!res || !res.text) {
        setGreeting(null);
        setStatusMsg("No unseen greeting for this device today.");
      } else {
        setGreeting(res);
      }
    } catch (err) {
      setError(
        err instanceof BffClientError
          ? err.detail
          : "Failed to check today's greeting."
      );
    }
  };

  const handleReplyTicket = useCallback(
    async (sid: number, reply: JarvisTurnReply) => {
      if (reply.ticket_id && reply.ticket_token) {
        try {
          await apiFetch("/api/jarvis/tts-ended", {
            method: "POST",
            body: { session_id: sid, ticket_id: reply.ticket_id },
          });
        } catch {
          // Best effort open window; still surface countdown
        }
        setVoiceTicket({
          ticketId: reply.ticket_id,
          ticketToken: reply.ticket_token,
          action: reply.action || reply.say,
          expiresAtMs: Date.now() + 10_000,
        });
      }
      if (reply.awaiting_tap) {
        void loadWrites();
      }
    },
    [loadWrites]
  );

  const pollSlowReply = useCallback(
    (sid: number, turnId: number, deadlineMs: number) => {
      const tick = async () => {
        if (Date.now() > deadlineMs) {
          setOrbState("idle");
          setStatusMsg("Slow turn timed out after 60s (delivered to Telegram if completed).");
          return;
        }
        try {
          const reply = await apiFetch<JarvisTurnReply | null>(
            `/api/jarvis/slow/${turnId}`,
            {
              method: "POST",
              body: { session_id: sid },
            }
          );
          if (reply && reply.say) {
            setTurns((prev) => [
              ...prev,
              {
                id: `jarvis-slow-${turnId}`,
                role: "jarvis",
                text: reply.say,
                at: new Date().toLocaleTimeString(),
                action: reply.action,
              },
            ]);
            setOrbState("idle");
            await handleReplyTicket(sid, reply);
            void loadWrites();
            return;
          }
        } catch (err) {
          setOrbState("idle");
          setError(
            err instanceof BffClientError
              ? err.detail
              : "Slow turn polling failed."
          );
          return;
        }
        slowPollTimerRef.current = window.setTimeout(
          () => void tick(),
          SLOW_POLL_INTERVAL_MS
        );
      };
      slowPollTimerRef.current = window.setTimeout(
        () => void tick(),
        SLOW_POLL_INTERVAL_MS
      );
    },
    [handleReplyTicket, loadWrites]
  );

  const sendTurn = async (e: React.FormEvent) => {
    e.preventDefault();
    const text = transcriptInput.trim();
    if (!text || busy) return;

    setBusy(true);
    setError(null);
    setStatusMsg(null);
    setOrbState("thinking");

    let sid = sessionId;
    if (!sid) {
      sid = await startSession();
      if (!sid) {
        setBusy(false);
        setOrbState("idle");
        return;
      }
    }

    setTranscriptInput("");
    setTurns((prev) => [
      ...prev,
      {
        id: `me-${Date.now()}`,
        role: "me",
        text,
        at: new Date().toLocaleTimeString(),
      },
    ]);

    try {
      const reply = await apiFetch<JarvisTurnReply>("/api/jarvis/turn", {
        method: "POST",
        body: { session_id: sid, transcript: text },
      });
      setTurns((prev) => [
        ...prev,
        {
          id: `jarvis-${reply.turn_id}-${Date.now()}`,
          role: "jarvis",
          text: reply.say,
          at: new Date().toLocaleTimeString(),
          action: reply.action,
          pendingSlow: Boolean(reply.slow),
        },
      ]);

      if (reply.slow) {
        setStatusMsg("Waiting for slow response (polling up to 60s)...");
        pollSlowReply(sid, reply.turn_id, Date.now() + SLOW_POLL_MAX_MS);
      } else {
        setOrbState("idle");
        await handleReplyTicket(sid, reply);
        void loadWrites();
      }
    } catch (err) {
      setOrbState("idle");
      setError(
        err instanceof BffClientError ? err.detail : "Failed to send Jarvis turn."
      );
    } finally {
      setBusy(false);
    }
  };

  const answerVoiceTicket = async (utterance: "yes" | "no") => {
    if (!voiceTicket || !sessionId) return;
    setError(null);
    try {
      const res = await apiFetch<JarvisConfirmOut>("/api/jarvis/confirm", {
        method: "POST",
        body: {
          session_id: sessionId,
          ticket_token: voiceTicket.ticketToken,
          utterance,
        },
      });
      setVoiceTicket(null);
      if (res.say) {
        setTurns((prev) => [
          ...prev,
          {
            id: `confirm-${Date.now()}`,
            role: "jarvis",
            text: res.say ?? `Confirmation outcome: ${res.outcome}`,
            at: new Date().toLocaleTimeString(),
          },
        ]);
      }
      setStatusMsg(`Voice ticket outcome: ${res.outcome}`);
      void loadWrites();
    } catch (err) {
      setError(
        err instanceof BffClientError
          ? err.detail
          : "Failed to answer voice confirmation ticket."
      );
    }
  };

  const requestWriteTicket = async (
    write: JarvisWriteOut,
    kind: "apply" | "undo"
  ) => {
    setError(null);
    setStatusMsg(null);
    try {
      const raw = await apiFetch<TicketResponse>(
        `/api/jarvis/writes/${write.write_id}/ticket`,
        {
          method: "POST",
          body: { kind },
        }
      );
      const ticket = normalizeTicketResponse(raw);
      if (!ticket) {
        setError("Server did not return a valid confirmation ticket.");
        return;
      }
      setWebTicketDialog({
        ticket,
        title: kind === "apply" ? "Apply Pending Jarvis Write" : "Undo Jarvis Write",
        confirmLabel: kind === "apply" ? "Apply Change" : "Undo Change",
        destructive: kind === "undo",
      });
    } catch (err) {
      setError(
        err instanceof BffClientError
          ? err.detail
          : `Failed to create ${kind} confirmation ticket.`
      );
    }
  };

  const handleOrbClick = () => {
    if (isMuted) return;
    if (!sessionId) {
      void startSession();
    } else if (orbState === "idle") {
      setOrbState("listening");
    } else if (orbState === "listening") {
      setOrbState("idle");
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Jarvis"
        subtitle="Session-scoped voice and text assistant with slow-turn polling and SEC-56 confirmation tickets."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Link
              href="/voice/live"
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 font-mono text-xs text-zinc-200 hover:border-zinc-700"
            >
              <Mic className="h-3.5 w-3.5" />
              Live Coach
            </Link>
            <ListeningLight state={listeningState} />
            <MuteSwitch isMuted={isMuted} onToggleMute={handleMuteToggle} />
          </div>
        }
      />

      {error && <ErrorState message={error} />}
      {statusMsg && (
        <div
          role="status"
          className="rounded-lg border border-emerald-500/30 bg-emerald-950/20 px-3.5 py-2.5 text-xs text-emerald-300"
        >
          {statusMsg}
        </div>
      )}

      {/* Session Controls + Orb */}
      <section className="obsidian-panel flex flex-col items-center gap-5 p-6">
        <div className="flex w-full flex-wrap items-center justify-between gap-2 border-b border-zinc-800 pb-3">
          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor="jarvis-device" className="font-mono text-xs text-zinc-400">
              Device:
            </label>
            <select
              id="jarvis-device"
              value={device}
              disabled={sessionId !== null}
              onChange={(e) => setDevice(e.target.value as JarvisDevice)}
              className="rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1 font-mono text-xs text-zinc-200 disabled:opacity-50"
            >
              <option value="mac">mac</option>
              <option value="phone">phone</option>
              <option value="server">server</option>
            </select>
            {sessionId !== null && (
              <span className="rounded border border-emerald-500/30 bg-emerald-950/40 px-2 py-0.5 font-mono text-xs text-emerald-300">
                Session #{sessionId}
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void fetchGreeting()}
              className="rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 font-mono text-xs text-zinc-300 hover:border-zinc-700"
            >
              Check Greeting
            </button>
            {sessionId === null ? (
              <button
                type="button"
                onClick={() => void startSession()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500 px-3 py-1.5 font-mono text-xs font-semibold text-zinc-950 hover:bg-emerald-400"
              >
                <Play className="h-3.5 w-3.5" />
                Start Session
              </button>
            ) : (
              <button
                type="button"
                onClick={() => void endSession()}
                className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-950/40 px-3 py-1.5 font-mono text-xs font-semibold text-rose-300 hover:bg-rose-900/40"
              >
                <Square className="h-3.5 w-3.5" />
                End Session
              </button>
            )}
          </div>
        </div>

        <Orb state={orbState} size={96} onClick={handleOrbClick} />

        <div className="text-center">
          <div className="font-mono text-xs uppercase tracking-widest text-zinc-400">
            Status: {orbState}
          </div>
          <p className="mt-1 text-xs text-zinc-400">
            {isMuted
              ? "Microphone is muted."
              : sessionId
                ? "Session active. Submit a turn below or tap the orb."
                : "Start a session or submit a turn below to talk to Jarvis."}
          </p>
        </div>

        {greeting && (
          <div className="w-full rounded-xl border border-indigo-500/30 bg-indigo-950/20 p-3.5 text-sm text-indigo-100">
            <div className="mb-1 flex items-center justify-between font-mono text-[11px] text-indigo-300">
              <span>Today&apos;s Greeting</span>
              <span>{greeting.speak ? "Spoken enabled" : "Quiet hours"}</span>
            </div>
            <p className="whitespace-pre-wrap break-words">{greeting.text}</p>
          </div>
        )}
      </section>

      <WakeToggle enabled={wakeEnabled} onToggle={(val) => void handleWakeToggle(val)} />

      {wakeEnabled && wakeFallbackNote && (
        <div
          role="status"
          data-wake-status={wakeEngineStatus}
          className="rounded-xl border border-amber-500/30 bg-amber-950/20 px-3.5 py-2.5 text-xs text-amber-200"
        >
          {wakeFallbackNote}
        </div>
      )}

      {/* 10s Voice Confirmation Ticket */}
      {voiceTicket && (
        <div className="flex flex-col gap-3 rounded-xl border border-amber-500/40 bg-amber-950/25 p-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-start gap-3">
            <ShieldCheck className="mt-0.5 h-5 w-5 shrink-0 text-amber-400" />
            <div className="min-w-0">
              <div className="text-sm font-semibold text-amber-200">
                Voice Confirmation Required ({voiceTicketLeft}s)
              </div>
              <p className="break-words text-xs text-amber-100/90">
                {voiceTicket.action}
              </p>
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <button
              type="button"
              onClick={() => void answerVoiceTicket("no")}
              className="rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:border-zinc-600"
            >
              Cancel (&quot;No&quot;)
            </button>
            <button
              type="button"
              onClick={() => void answerVoiceTicket("yes")}
              className="rounded-lg bg-amber-500 px-3 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-amber-400"
            >
              Confirm (&quot;Yes&quot;)
            </button>
          </div>
        </div>
      )}

      {/* Turn Composer */}
      <form onSubmit={sendTurn} className="obsidian-panel space-y-3 p-4">
        <label htmlFor="jarvis-turn" className="block font-mono text-xs text-zinc-400">
          Send a turn to Jarvis
        </label>
        <div className="flex flex-col gap-2 sm:flex-row">
          <input
            id="jarvis-turn"
            type="text"
            value={transcriptInput}
            onChange={(e) => setTranscriptInput(e.target.value)}
            placeholder="Ask Jarvis about today's plan, syllabus, or status..."
            className="min-w-0 flex-1 rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:border-emerald-500 focus:outline-none"
          />
          <button
            type="submit"
            disabled={!transcriptInput.trim() || busy}
            className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-emerald-500 px-4 py-2 text-xs font-semibold text-zinc-950 hover:bg-emerald-400 disabled:opacity-40"
          >
            <Send className="h-3.5 w-3.5" />
            {busy ? "Sending..." : "Send"}
          </button>
        </div>
      </form>

      {/* Transcript */}
      <section className="obsidian-panel space-y-3 p-4">
        <div className="flex items-center gap-2 border-b border-zinc-800 pb-2.5 font-mono text-xs uppercase text-zinc-400">
          <Terminal className="h-4 w-4 text-emerald-400" />
          <span>Session Transcript</span>
        </div>

        {turns.length === 0 ? (
          <p className="text-xs text-zinc-400">
            No turns in this session yet. Send a message above to start talking to Jarvis.
          </p>
        ) : (
          <div className="space-y-2.5">
            {turns.map((turn) => (
              <div
                key={turn.id}
                className={`rounded-lg border p-3 text-sm ${
                  turn.role === "me"
                    ? "ml-4 border-zinc-700/70 bg-zinc-900/70 sm:ml-8"
                    : "mr-4 border-emerald-500/20 bg-emerald-950/20 sm:mr-8"
                }`}
              >
                <div className="mb-1 flex items-center justify-between font-mono text-[11px] text-zinc-400">
                  <span>{turn.role === "me" ? "You" : "Jarvis"}</span>
                  <span>{turn.at}</span>
                </div>
                <p className="whitespace-pre-wrap break-words text-zinc-100">
                  {turn.text}
                </p>
                {turn.action && (
                  <div className="mt-1.5 font-mono text-[11px] text-emerald-400">
                    action: {turn.action}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Awaiting Taps & Recent Changes */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <section className="obsidian-panel space-y-3 p-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 font-mono text-xs uppercase text-amber-300">
              <Clock className="h-4 w-4" />
              <span>Awaiting Tap ({awaiting.length})</span>
            </div>
            <button
              type="button"
              onClick={() => void loadWrites()}
              className="rounded border border-zinc-800 p-1 text-zinc-400 hover:text-zinc-200"
              aria-label="Refresh Jarvis writes"
            >
              <RefreshCw className="h-3.5 w-3.5" />
            </button>
          </div>
          {awaiting.length === 0 ? (
            <EmptyState
              title="No pending taps"
              description="Large Jarvis writes waiting for web tap confirmation appear here."
            />
          ) : (
            <div className="space-y-2.5">
              {awaiting.map((w) => (
                <div
                  key={w.write_id}
                  className="flex flex-col gap-2 rounded-lg border border-zinc-800 bg-zinc-950 p-3 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="min-w-0">
                    <p className="break-words text-xs font-medium text-zinc-100">
                      {w.summary}
                    </p>
                    {w.tap_by && (
                      <div className="mt-0.5 font-mono text-[10px] text-zinc-400">
                        Expires: {new Date(w.tap_by).toLocaleString()}
                      </div>
                    )}
                  </div>
                  <button
                    type="button"
                    onClick={() => void requestWriteTicket(w, "apply")}
                    className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-950/40 px-2.5 py-1.5 font-mono text-xs text-emerald-300 hover:bg-emerald-900/40"
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    Apply
                  </button>
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="obsidian-panel space-y-3 p-4">
          <div className="font-mono text-xs uppercase text-zinc-400">
            Recent Changes ({recentChanges.length})
          </div>
          {recentChanges.length === 0 ? (
            <EmptyState
              title="No recent Jarvis writes"
              description="Completed or cancelled Jarvis actions are logged here."
            />
          ) : (
            <div className="space-y-2.5">
              {recentChanges.map((w) => (
                <div
                  key={w.write_id}
                  className="flex flex-col gap-2 rounded-lg border border-zinc-800 bg-zinc-950 p-3 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="min-w-0">
                    <p className="break-words text-xs text-zinc-200">{w.summary}</p>
                    <div className="mt-0.5 font-mono text-[10px] text-zinc-400">
                      {w.status} · {new Date(w.at).toLocaleString()}
                    </div>
                  </div>
                  {w.can_undo && (
                    <button
                      type="button"
                      onClick={() => void requestWriteTicket(w, "undo")}
                      className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-amber-500/40 bg-amber-950/40 px-2.5 py-1.5 font-mono text-xs text-amber-300 hover:bg-amber-900/40"
                    >
                      <RotateCcw className="h-3.5 w-3.5" />
                      Undo
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </section>
      </div>

      <ConfirmDialog
        ticket={webTicketDialog?.ticket ?? null}
        title={webTicketDialog?.title}
        confirmLabel={webTicketDialog?.confirmLabel}
        destructive={webTicketDialog?.destructive}
        onClose={() => setWebTicketDialog(null)}
        onConfirmed={(res) => {
          setStatusMsg(res.message || "Jarvis write confirmed.");
          void loadWrites();
        }}
      />
    </div>
  );
}
