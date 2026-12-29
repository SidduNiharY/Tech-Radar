"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  CheckCircle2,
  Clock,
  Mic,
  MicOff,
  Play,
  RefreshCw,
  RotateCcw,
  Send,
  ShieldCheck,
  Square,
  Terminal,
  Volume2,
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
import { levelFromAnalyser } from "@/lib/audio-levels";
import { Orb, type OrbState } from "@/components/orb";
import {
  ListeningLight,
  type ListeningState,
} from "@/components/jarvis/listening-light";
import { WakeToggle } from "@/components/jarvis/wake-toggle";
import { MuteSwitch } from "@/components/jarvis/mute-switch";
import { Streamdown } from "@/components/ask/streamdown";
import {
  LivePipelineGraph,
  type PipelineMode,
  type PipelineStageKey,
} from "@/components/diagrams/live-pipeline";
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
  viaVoice?: boolean;
  action?: string | null;
  pendingSlow?: boolean;
  audioUrl?: string | null;
}

interface ActiveVoiceTicket {
  ticketId: number;
  ticketToken: string;
  action: string;
  expiresAtMs: number;
}

const SLOW_POLL_INTERVAL_MS = 2000;
const SLOW_POLL_MAX_MS = 60_000;
const MAX_RECORDING_MS = 45_000;
const MAX_AUDIO_BYTES = 512 * 1024;

function chooseRecorderMime(): string {
  if (typeof MediaRecorder === "undefined") return "";
  const candidates = [
    "audio/ogg;codecs=opus",
    "audio/webm;codecs=opus",
    "audio/webm",
    "audio/mp4",
  ];
  for (const mime of candidates) {
    if (MediaRecorder.isTypeSupported(mime)) return mime;
  }
  return "";
}

async function blobToBase64(blob: Blob): Promise<string> {
  const buf = await blob.arrayBuffer();
  const bytes = new Uint8Array(buf);
  let binary = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

function base64ToAudioUrl(b64: string, mime = "audio/ogg"): string | null {
  try {
    const raw = atob(b64);
    const bytes = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i++) {
      bytes[i] = raw.charCodeAt(i);
    }
    return URL.createObjectURL(new Blob([bytes], { type: mime }));
  } catch {
    return null;
  }
}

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

  // 100% local voice recording state (zero cloud speech APIs)
  const [recording, setRecording] = useState(false);
  const [recordingSec, setRecordingSec] = useState(0);
  const [micLevel, setMicLevel] = useState(0);
  const [pipelineMode, setPipelineMode] = useState<PipelineMode>("jarvis-voice");
  const [pipelineStage, setPipelineStage] = useState<PipelineStageKey>("idle");
  const [pipelineMessage, setPipelineMessage] = useState<string>(
    "Tap the Orb or Speak button to record 100% locally on your tailnet"
  );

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
  const recorderRef = useRef<MediaRecorder | null>(null);
  const recordStreamRef = useRef<MediaStream | null>(null);
  const recordChunksRef = useRef<Blob[]>([]);
  const recordTimerRef = useRef<number | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const analyserRef = useRef<AnalyserNode | null>(null);
  const rafRef = useRef<number | null>(null);
  const cancelRecordingRef = useRef(false);
  const replyAudioRef = useRef<HTMLAudioElement | null>(null);
  const blobUrlsRef = useRef<string[]>([]);

  const loadWrites = useCallback(async () => {
    try {
      const [awaitingRes, recentRes] = await Promise.all([
        apiFetch<JarvisWriteOut[]>("/api/jarvis/awaiting"),
        apiFetch<JarvisWriteOut[]>("/api/jarvis/recent-changes"),
      ]);
      setAwaiting(Array.isArray(awaitingRes) ? awaitingRes : []);
      setRecentChanges(Array.isArray(recentRes) ? recentRes : []);
    } catch {
      // Keep lists honest if API is unreachable
    }
  }, []);

  useEffect(() => {
    void loadWrites();
  }, [loadWrites]);

  const cleanupRecordingHardware = useCallback(() => {
    if (rafRef.current !== null && typeof window !== "undefined") {
      window.cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    if (recordTimerRef.current !== null && typeof window !== "undefined") {
      window.clearInterval(recordTimerRef.current);
      recordTimerRef.current = null;
    }
    if (recordStreamRef.current) {
      for (const track of recordStreamRef.current.getTracks()) {
        track.stop();
      }
      recordStreamRef.current = null;
    }
    if (audioCtxRef.current) {
      void audioCtxRef.current.close().catch(() => undefined);
      audioCtxRef.current = null;
    }
    analyserRef.current = null;
    setMicLevel(0);
    setRecording(false);
    setRecordingSec(0);
  }, []);

  useEffect(() => {
    const engine = new OfflineWakeWordEngine({
      onListeningStateChange: (next) => setListeningState(next),
      onStatusChange: (status) => setWakeEngineStatus(status),
      onFallback: (reason) => setWakeFallbackNote(reason),
      onWake: () => setOrbState("listening"),
    });
    detectorRef.current = engine;
    const createdUrls = blobUrlsRef.current;
    return () => {
      engine.stop();
      cleanupRecordingHardware();
      if (slowPollTimerRef.current !== null) {
        window.clearTimeout(slowPollTimerRef.current);
      }
      for (const u of createdUrls) {
        URL.revokeObjectURL(u);
      }
    };
  }, [cleanupRecordingHardware]);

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

  const playLocalAudio = useCallback(
    (audioUrl: string | null) => {
      if (!audioUrl || isMuted || !replyAudioRef.current) return;
      const el = replyAudioRef.current;
      el.src = audioUrl;
      setOrbState("speaking");
      setPipelineStage("speaking");
      setPipelineMessage("Speaking local Kokoro voice reply...");
      el.onended = () => {
        setOrbState("idle");
        setPipelineStage("completed");
        setPipelineMessage("Voice reply complete.");
      };
      el.onerror = () => {
        setOrbState("idle");
        setPipelineStage("completed");
      };
      void el.play().catch(() => {
        setOrbState("idle");
        setPipelineStage("completed");
      });
    },
    [isMuted]
  );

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
      if (recording) {
        cancelRecordingRef.current = true;
        recorderRef.current?.stop();
        cleanupRecordingHardware();
      }
      if (replyAudioRef.current) {
        replyAudioRef.current.pause();
      }
      setListeningState("off");
      setOrbState("idle");
    } else if (wakeEnabled) {
      void handleWakeToggle(true);
    }
  };

  const startSession = useCallback(async (): Promise<number | null> => {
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
  }, [device]);

  const endSession = async () => {
    if (!sessionId) return;
    stopSlowPoll();
    if (recording) {
      cancelRecordingRef.current = true;
      recorderRef.current?.stop();
      cleanupRecordingHardware();
    }
    setError(null);
    try {
      await apiFetch(`/api/jarvis/sessions/${sessionId}/end`, {
        method: "POST",
      });
      setStatusMsg(`Session #${sessionId} ended.`);
      setSessionId(null);
      setVoiceTicket(null);
      setOrbState("idle");
      setPipelineStage("idle");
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
    (sid: number, turnId: number, deadlineMs: number, placeholderUserId?: string) => {
      const tick = async () => {
        if (Date.now() > deadlineMs) {
          setOrbState("idle");
          setPipelineStage("error");
          setPipelineMessage("Timed out after 60s (delivered to Telegram if completed).");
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
            const audioUrl = reply.audio_b64
              ? base64ToAudioUrl(reply.audio_b64, reply.audio_mime ?? "audio/ogg")
              : null;
            if (audioUrl) blobUrlsRef.current.push(audioUrl);

            setTurns((prev) => {
              const updated = placeholderUserId && reply.transcript
                ? prev.map((t) =>
                    t.id === placeholderUserId
                      ? { ...t, text: reply.transcript as string }
                      : t
                  )
                : prev;
              return [
                ...updated,
                {
                  id: `jarvis-slow-${turnId}`,
                  role: "jarvis",
                  text: reply.say,
                  at: new Date().toLocaleTimeString(),
                  action: reply.action,
                  audioUrl,
                },
              ];
            });
            if (audioUrl && !isMuted) {
              playLocalAudio(audioUrl);
            } else {
              setOrbState("idle");
              setPipelineStage("completed");
              setPipelineMessage("Jarvis reply received.");
            }
            await handleReplyTicket(sid, reply);
            void loadWrites();
            return;
          }
        } catch (err) {
          setOrbState("idle");
          setPipelineStage("error");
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
    [handleReplyTicket, isMuted, loadWrites, playLocalAudio]
  );

  const sendVoiceBlob = useCallback(
    async (blob: Blob) => {
      if (blob.size < 16) {
        setStatusMsg("Recording was too short—tap the Orb and speak for a second or two.");
        setOrbState("idle");
        setPipelineStage("idle");
        return;
      }
      if (blob.size > MAX_AUDIO_BYTES) {
        setError("Voice clip exceeded 512 KB limit—please keep clips under 45 seconds.");
        setOrbState("idle");
        setPipelineStage("error");
        return;
      }

      setBusy(true);
      setError(null);
      setStatusMsg(null);
      setPipelineMode("jarvis-voice");
      setPipelineStage("retrieving");
      setPipelineMessage("Transcribing locally on TUF via Faster-Whisper...");
      setOrbState("thinking");

      let sid = sessionId;
      if (!sid) {
        sid = await startSession();
        if (!sid) {
          setBusy(false);
          setOrbState("idle");
          setPipelineStage("error");
          return;
        }
      }

      const userTurnUiId = `me-voice-${Date.now()}`;
      setTurns((prev) => [
        ...prev,
        {
          id: userTurnUiId,
          role: "me",
          viaVoice: true,
          text: `Voice clip (${Math.max(1, Math.round(blob.size / 1024))} KB) — transcribing locally...`,
          at: new Date().toLocaleTimeString(),
        },
      ]);

      try {
        const audioB64 = await blobToBase64(blob);
        setPipelineStage("reranking");
        setPipelineMessage("Routing voice command & running local LLM...");

        const reply = await apiFetch<JarvisTurnReply>("/api/jarvis/voice-turn", {
          method: "POST",
          body: {
            session_id: sid,
            audio_b64: audioB64,
            want_tts: !isMuted,
          },
        });

        const audioUrl = reply.audio_b64
          ? base64ToAudioUrl(reply.audio_b64, reply.audio_mime ?? "audio/ogg")
          : null;
        if (audioUrl) blobUrlsRef.current.push(audioUrl);

        setTurns((prev) => {
          const updated = prev.map((t) =>
            t.id === userTurnUiId
              ? {
                  ...t,
                  text: reply.transcript
                    ? reply.transcript
                    : "Voice clip sent (local STT)",
                }
              : t
          );
          return [
            ...updated,
            {
              id: `jarvis-voice-${reply.turn_id}-${Date.now()}`,
              role: "jarvis",
              text: reply.say,
              at: new Date().toLocaleTimeString(),
              action: reply.action,
              pendingSlow: Boolean(reply.slow),
              audioUrl,
            },
          ];
        });

        if (reply.slow) {
          setPipelineStage("answering");
          setPipelineMessage("Local GPU still thinking (polling up to 60s)...");
          setStatusMsg("Waiting for local voice response (polling up to 60s)...");
          pollSlowReply(sid, reply.turn_id, Date.now() + SLOW_POLL_MAX_MS, userTurnUiId);
        } else if (audioUrl && !isMuted) {
          playLocalAudio(audioUrl);
          await handleReplyTicket(sid, reply);
          void loadWrites();
        } else {
          setOrbState("idle");
          setPipelineStage("completed");
          setPipelineMessage("Local voice turn complete.");
          await handleReplyTicket(sid, reply);
          void loadWrites();
        }
      } catch (err) {
        setOrbState("idle");
        setPipelineStage("error");
        setPipelineMessage("Local voice turn failed.");
        setError(
          err instanceof BffClientError
            ? err.detail
            : "Failed to send local voice clip to Jarvis."
        );
      } finally {
        setBusy(false);
      }
    },
    [
      handleReplyTicket,
      isMuted,
      loadWrites,
      playLocalAudio,
      pollSlowReply,
      sessionId,
      startSession,
    ]
  );

  const startLocalRecording = useCallback(async () => {
    if (isMuted || busy || recording) return;
    setError(null);
    setStatusMsg(null);

    if (
      typeof navigator === "undefined" ||
      !navigator.mediaDevices?.getUserMedia ||
      typeof MediaRecorder === "undefined"
    ) {
      setError(
        "Browser microphone recording is unavailable here. Use the text composer below."
      );
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      recordStreamRef.current = stream;
      recordChunksRef.current = [];
      cancelRecordingRef.current = false;

      if (typeof AudioContext !== "undefined") {
        const ctx = new AudioContext();
        audioCtxRef.current = ctx;
        const src = ctx.createMediaStreamSource(stream);
        const analyser = ctx.createAnalyser();
        analyser.fftSize = 256;
        src.connect(analyser);
        analyserRef.current = analyser;
        const tickLevel = () => {
          setMicLevel(levelFromAnalyser(analyserRef.current));
          rafRef.current = window.requestAnimationFrame(tickLevel);
        };
        rafRef.current = window.requestAnimationFrame(tickLevel);
      }

      const mimeType = chooseRecorderMime();
      const recorder = new MediaRecorder(stream, {
        ...(mimeType ? { mimeType } : {}),
        audioBitsPerSecond: 24_000,
      });
      recorderRef.current = recorder;

      recorder.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) {
          recordChunksRef.current.push(ev.data);
        }
      };

      recorder.onstop = () => {
        const wasCancelled = cancelRecordingRef.current;
        const chunks = [...recordChunksRef.current];
        const finalType = recorder.mimeType || mimeType || "audio/webm";
        cleanupRecordingHardware();
        if (!wasCancelled && chunks.length > 0) {
          const blob = new Blob(chunks, { type: finalType });
          void sendVoiceBlob(blob);
        } else {
          setOrbState("idle");
          setPipelineStage("idle");
        }
      };

      recorder.start(250);
      setRecording(true);
      setRecordingSec(0);
      setOrbState("listening");
      setListeningState("stream");
      setPipelineMode("jarvis-voice");
      setPipelineStage("input");
      setPipelineMessage("Listening locally — click Stop & Send when finished");

      const startedAt = Date.now();
      recordTimerRef.current = window.setInterval(() => {
        const sec = Math.floor((Date.now() - startedAt) / 1000);
        setRecordingSec(sec);
        if (Date.now() - startedAt >= MAX_RECORDING_MS) {
          recorder.stop();
        }
      }, 250);
    } catch {
      cleanupRecordingHardware();
      setOrbState("idle");
      setError(
        "Microphone permission was denied or no microphone was detected."
      );
    }
  }, [busy, cleanupRecordingHardware, isMuted, recording, sendVoiceBlob]);

  const stopLocalRecording = useCallback((cancel = false) => {
    cancelRecordingRef.current = cancel;
    if (recorderRef.current && recorderRef.current.state !== "inactive") {
      recorderRef.current.stop();
    } else {
      cleanupRecordingHardware();
    }
    setListeningState("off");
  }, [cleanupRecordingHardware]);

  const sendTurn = async (e: React.FormEvent) => {
    e.preventDefault();
    const text = transcriptInput.trim();
    if (!text || busy) return;

    setBusy(true);
    setError(null);
    setStatusMsg(null);
    setOrbState("thinking");
    setPipelineMode("jarvis-text");
    setPipelineStage("retrieving");
    setPipelineMessage("Routing command through SEC-45 isolated Jarvis router...");

    let sid = sessionId;
    if (!sid) {
      sid = await startSession();
      if (!sid) {
        setBusy(false);
        setOrbState("idle");
        setPipelineStage("error");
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
      setPipelineStage("answering");
      setPipelineMessage("Waiting for local Ollama GPU response...");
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
        setPipelineStage("answering");
        setPipelineMessage("Running slow deep query on local GPU (polling up to 60s)...");
        setStatusMsg("Waiting for slow response (polling up to 60s)...");
        pollSlowReply(sid, reply.turn_id, Date.now() + SLOW_POLL_MAX_MS);
      } else {
        setOrbState("idle");
        setPipelineStage("completed");
        setPipelineMessage("Jarvis reply complete.");
        await handleReplyTicket(sid, reply);
        void loadWrites();
      }
    } catch (err) {
      setOrbState("idle");
      setPipelineStage("error");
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
    if (isMuted || busy) return;
    if (recording) {
      stopLocalRecording(false);
    } else {
      void startLocalRecording();
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Jarvis"
        subtitle="100% local voice and text assistant — zero cloud speech APIs, live execution diagrams, and SEC-56 confirmation tickets."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Link
              href="/voice/live"
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700/70 bg-slate-900/70 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-cyan-400/50"
            >
              <Mic className="h-3.5 w-3.5 text-cyan-300" />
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
          className="rounded-xl border border-emerald-400/35 bg-emerald-950/30 px-4 py-2.5 text-xs font-medium text-emerald-200 backdrop-blur-md"
        >
          {statusMsg}
        </div>
      )}

      {/* Midnight Aurora Orb & Local Voice Stage */}
      <section className="aurora-hero flex flex-col items-center gap-5 p-6">
        <div className="flex w-full flex-wrap items-center justify-between gap-2 border-b border-slate-700/60 pb-3.5">
          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor="jarvis-device" className="text-xs font-medium text-slate-300">
              Device:
            </label>
            <select
              id="jarvis-device"
              value={device}
              disabled={sessionId !== null}
              onChange={(e) => setDevice(e.target.value as JarvisDevice)}
              className="rounded-xl border border-slate-700/80 bg-slate-950/80 px-3 py-1 font-mono text-xs text-slate-100 disabled:opacity-50"
            >
              <option value="mac">mac</option>
              <option value="phone">phone</option>
              <option value="server">server</option>
            </select>
            {sessionId !== null && (
              <span className="rounded-full border border-emerald-400/35 bg-emerald-500/15 px-2.5 py-0.5 font-mono text-xs text-emerald-300">
                Session #{sessionId}
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void fetchGreeting()}
              className="rounded-xl border border-slate-700/80 bg-slate-900/75 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-cyan-400/45"
            >
              Check Greeting
            </button>
            {sessionId === null ? (
              <button
                type="button"
                onClick={() => void startSession()}
                className="aurora-btn-primary inline-flex items-center gap-1.5 rounded-xl px-3.5 py-1.5 text-xs"
              >
                <Play className="h-3.5 w-3.5" />
                Start Session
              </button>
            ) : (
              <button
                type="button"
                onClick={() => void endSession()}
                className="inline-flex items-center gap-1.5 rounded-xl border border-rose-400/45 bg-rose-950/45 px-3.5 py-1.5 text-xs font-semibold text-rose-200 hover:bg-rose-900/50"
              >
                <Square className="h-3.5 w-3.5" />
                End Session
              </button>
            )}
          </div>
        </div>

        <Orb
          state={orbState}
          audioLevel={recording ? micLevel : 0}
          size={112}
          label={recording ? "Stop recording and send to Jarvis" : "Tap to speak to Jarvis"}
          onClick={handleOrbClick}
        />

        {/* Primary Local Voice Talk Controls */}
        <div className="flex flex-col items-center gap-3 text-center">
          <div className="font-mono text-xs uppercase tracking-widest text-cyan-300">
            {recording
              ? `Recording locally · ${recordingSec}s / 45s`
              : `Status: ${orbState}`}
          </div>

          {recording && (
            <div className="flex h-7 items-end gap-1" aria-hidden="true">
              {[0.35, 0.65, 1.0, 0.85, 0.55, 0.9, 0.45].map((weight, i) => (
                <span
                  key={i}
                  className="w-1.5 rounded-full bg-gradient-to-t from-cyan-400 to-emerald-300 transition-all duration-75"
                  style={{
                    height: `${Math.max(20, Math.min(100, Math.round((0.15 + micLevel * weight) * 100)))}%`,
                  }}
                />
              ))}
            </div>
          )}

          <div className="flex flex-wrap items-center justify-center gap-2.5">
            {!recording ? (
              <button
                type="button"
                disabled={isMuted || busy}
                onClick={() => void startLocalRecording()}
                className="aurora-btn-primary inline-flex items-center gap-2 rounded-xl px-5 py-2.5 text-xs sm:text-sm disabled:opacity-40"
              >
                <Mic className="h-4 w-4" />
                {busy ? "Processing locally..." : "Tap to Speak (100% Local)"}
              </button>
            ) : (
              <>
                <button
                  type="button"
                  onClick={() => stopLocalRecording(false)}
                  className="inline-flex items-center gap-2 rounded-xl bg-emerald-400 px-5 py-2.5 text-xs font-semibold text-slate-950 shadow-lg hover:bg-emerald-300 sm:text-sm"
                >
                  <Send className="h-4 w-4" />
                  Stop &amp; Send ({recordingSec}s)
                </button>
                <button
                  type="button"
                  onClick={() => stopLocalRecording(true)}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-slate-600/80 bg-slate-900/80 px-4 py-2.5 text-xs font-medium text-slate-200 hover:border-rose-400/50 hover:text-rose-200"
                >
                  <MicOff className="h-4 w-4" />
                  Cancel
                </button>
              </>
            )}
          </div>

          <p className="max-w-lg text-xs text-slate-300/85">
            {isMuted
              ? "Microphone and spoken replies are muted."
              : "Audio stays strictly inside your Tailscale network—transcribed locally on TUF via Faster-Whisper and spoken via Kokoro ONNX."}
          </p>
        </div>

        <audio ref={replyAudioRef} className="hidden" />

        {greeting && (
          <div className="w-full rounded-xl border border-indigo-400/35 bg-indigo-950/35 p-4 text-sm text-indigo-100">
            <div className="mb-1 flex items-center justify-between font-mono text-[11px] text-cyan-300">
              <span>Today&apos;s Greeting</span>
              <span>{greeting.speak ? "Spoken enabled" : "Quiet hours"}</span>
            </div>
            <p className="whitespace-pre-wrap break-words">{greeting.text}</p>
          </div>
        )}
      </section>

      {/* Live Jarvis Pipeline Visualization */}
      <LivePipelineGraph
        mode={pipelineMode}
        stage={pipelineStage}
        active={recording || busy || orbState === "thinking" || orbState === "speaking"}
        statusMessage={pipelineMessage}
        compact
      />

      <WakeToggle enabled={wakeEnabled} onToggle={(val) => void handleWakeToggle(val)} />

      {wakeEnabled && wakeFallbackNote && (
        <div
          role="status"
          data-wake-status={wakeEngineStatus}
          className="rounded-xl border border-amber-400/35 bg-amber-950/30 px-4 py-2.5 text-xs text-amber-200"
        >
          {wakeFallbackNote}
        </div>
      )}

      {/* 10s Voice Confirmation Ticket */}
      {voiceTicket && (
        <div className="flex flex-col gap-3 rounded-2xl border border-amber-400/45 bg-amber-950/35 p-4 backdrop-blur-md sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-start gap-3">
            <ShieldCheck className="mt-0.5 h-5 w-5 shrink-0 text-amber-300" />
            <div className="min-w-0">
              <div className="text-sm font-semibold text-amber-100">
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
              className="rounded-xl border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-slate-500"
            >
              Cancel (&quot;No&quot;)
            </button>
            <button
              type="button"
              onClick={() => void answerVoiceTicket("yes")}
              className="rounded-xl bg-amber-400 px-3.5 py-1.5 text-xs font-semibold text-slate-950 hover:bg-amber-300"
            >
              Confirm (&quot;Yes&quot;)
            </button>
          </div>
        </div>
      )}

      {/* Text Turn Composer */}
      <form onSubmit={sendTurn} className="aurora-panel space-y-3 p-4 sm:p-5">
        <label htmlFor="jarvis-turn" className="block text-xs font-semibold text-slate-300">
          Or type a command to Jarvis
        </label>
        <div className="flex flex-col gap-2.5 sm:flex-row">
          <input
            id="jarvis-turn"
            type="text"
            value={transcriptInput}
            onChange={(e) => setTranscriptInput(e.target.value)}
            placeholder="Ask Jarvis about today's plan, syllabus, vault notes, or system status..."
            className="min-w-0 flex-1 rounded-xl border border-slate-700/80 bg-slate-950/75 px-3.5 py-2.5 text-sm text-slate-100 placeholder:text-slate-400 focus:border-cyan-400 focus:outline-none focus:ring-2 focus:ring-cyan-400/20"
          />
          <button
            type="submit"
            disabled={!transcriptInput.trim() || busy}
            className="aurora-btn-primary inline-flex items-center justify-center gap-1.5 rounded-xl px-5 py-2.5 text-xs disabled:opacity-40"
          >
            <Send className="h-3.5 w-3.5" />
            {busy ? "Sending..." : "Send"}
          </button>
        </div>
      </form>

      {/* Session Transcript with Diagram-Capable Streamdown */}
      <section className="aurora-panel space-y-3.5 p-5">
        <div className="flex items-center gap-2 border-b border-slate-800/80 pb-3 text-xs font-semibold uppercase tracking-wider text-slate-300">
          <Terminal className="h-4 w-4 text-cyan-300" />
          <span>Session Transcript</span>
        </div>

        {turns.length === 0 ? (
          <p className="text-sm text-slate-400">
            No turns in this session yet. Tap the Orb to speak locally or type a message above.
          </p>
        ) : (
          <div className="space-y-3">
            {turns.map((turn) => (
              <div
                key={turn.id}
                className={`rounded-2xl border p-4 text-sm ${
                  turn.role === "me"
                    ? "ml-4 border-indigo-400/25 bg-indigo-950/30 sm:ml-10"
                    : "mr-4 border-cyan-400/25 bg-slate-950/75 sm:mr-10"
                }`}
              >
                <div className="mb-1.5 flex items-center justify-between font-mono text-[11px] text-slate-400">
                  <span className="inline-flex items-center gap-1.5 font-semibold text-slate-200">
                    {turn.viaVoice && <Mic className="h-3 w-3 text-cyan-300" />}
                    {turn.role === "me" ? "You" : "Jarvis"}
                  </span>
                  <div className="flex items-center gap-2">
                    {turn.audioUrl && (
                      <button
                        type="button"
                        onClick={() => playLocalAudio(turn.audioUrl ?? null)}
                        className="inline-flex items-center gap-1 rounded-full border border-cyan-400/35 bg-cyan-500/15 px-2 py-0.5 text-[10px] text-cyan-200 hover:bg-cyan-500/25"
                      >
                        <Volume2 className="h-3 w-3" />
                        Play Voice
                      </button>
                    )}
                    <span>{turn.at}</span>
                  </div>
                </div>
                {turn.role === "jarvis" ? (
                  <Streamdown content={turn.text} />
                ) : (
                  <p className="whitespace-pre-wrap break-words text-slate-100">
                    {turn.text}
                  </p>
                )}
                {turn.action && (
                  <div className="mt-2 font-mono text-[11px] text-emerald-300">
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
        <section className="aurora-panel space-y-3 p-5">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-amber-300">
              <Clock className="h-4 w-4" />
              <span>Awaiting Tap ({awaiting.length})</span>
            </div>
            <button
              type="button"
              onClick={() => void loadWrites()}
              className="rounded-lg border border-slate-700/70 p-1.5 text-slate-300 hover:border-cyan-400/45 hover:text-cyan-200"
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
                  className="flex flex-col gap-2 rounded-xl border border-slate-700/70 bg-slate-950/70 p-3.5 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="min-w-0">
                    <p className="break-words text-xs font-medium text-slate-100">
                      {w.summary}
                    </p>
                    {w.tap_by && (
                      <div className="mt-0.5 font-mono text-[10px] text-slate-400">
                        Expires: {new Date(w.tap_by).toLocaleString()}
                      </div>
                    )}
                  </div>
                  <button
                    type="button"
                    onClick={() => void requestWriteTicket(w, "apply")}
                    className="inline-flex shrink-0 items-center gap-1 rounded-xl border border-emerald-400/40 bg-emerald-500/15 px-3 py-1.5 font-mono text-xs text-emerald-200 hover:bg-emerald-500/25"
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    Apply
                  </button>
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="aurora-panel space-y-3 p-5">
          <div className="text-xs font-semibold uppercase tracking-wider text-slate-300">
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
                  className="flex flex-col gap-2 rounded-xl border border-slate-700/70 bg-slate-950/70 p-3.5 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="min-w-0">
                    <p className="break-words text-xs text-slate-200">{w.summary}</p>
                    <div className="mt-0.5 font-mono text-[10px] text-slate-400">
                      {w.status} · {new Date(w.at).toLocaleString()}
                    </div>
                  </div>
                  {w.can_undo && (
                    <button
                      type="button"
                      onClick={() => void requestWriteTicket(w, "undo")}
                      className="inline-flex shrink-0 items-center gap-1 rounded-xl border border-rose-400/40 bg-rose-500/15 px-3 py-1.5 font-mono text-xs text-rose-200 hover:bg-rose-500/25"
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
        onConfirmed={() => {
          setStatusMsg("Jarvis change confirmed.");
          void loadWrites();
        }}
      />
    </div>
  );
}
