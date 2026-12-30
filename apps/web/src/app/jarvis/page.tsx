"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  CheckCircle2,
  Clock,
  Mic,
  PhoneOff,
  Play,
  Radio,
  RefreshCw,
  RotateCcw,
  Send,
  ShieldCheck,
  Square,
  Terminal,
} from "lucide-react";
import { apiFetch, BffClientError, getTabSessionId } from "@/lib/api/client";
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
import { InteractiveDiagram } from "@/components/diagrams/interactive-diagram";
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
}

interface ActiveVoiceTicket {
  ticketId: number;
  ticketToken: string;
  action: string;
  expiresAtMs: number;
}

interface LiveDataChannelEvent {
  type:
    | "bot-started-speaking"
    | "bot-stopped-speaking"
    | "user-started-speaking"
    | "user-stopped-speaking"
    | "bot-thinking"
    | "user-transcription"
    | "bot-transcription"
    | "live-diagram"
    | "live-status";
  text?: string;
  code?: string;
  final?: boolean;
  stt_ready?: boolean;
  tts_ready?: boolean;
  model?: string;
}

const SLOW_POLL_INTERVAL_MS = 2000;
const SLOW_POLL_MAX_MS = 60_000;
const OFFER_TIMEOUT_MS = 10_000;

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

  // Real-time Gemini-Live WebRTC state (100% local on TUF via voice-live)
  const [liveConnected, setLiveConnected] = useState(false);
  const [liveConnecting, setLiveConnecting] = useState(false);
  const [liveSessionId, setLiveSessionId] = useState<string | null>(null);
  const liveSessionIdRef = useRef<string | null>(null);
  const [liveAudioLevel, setLiveAudioLevel] = useState(0);
  const [liveModelBadge, setLiveModelBadge] = useState<string | null>(null);
  const [liveDiagramCode, setLiveDiagramCode] = useState<string | null>(null);

  const [pipelineMode, setPipelineMode] = useState<PipelineMode>("jarvis-voice");
  const [pipelineStage, setPipelineStage] = useState<PipelineStageKey>("idle");
  const [pipelineMessage, setPipelineMessage] = useState<string>(
    "Tap Go Live (or click the Orb) for continuous hands-free voice conversation"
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

  // WebRTC live session refs
  const pcRef = useRef<RTCPeerConnection | null>(null);
  const dcRef = useRef<RTCDataChannel | null>(null);
  const localStreamRef = useRef<MediaStream | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const micAnalyserRef = useRef<AnalyserNode | null>(null);
  const remoteAnalyserRef = useRef<AnalyserNode | null>(null);
  const rafRef = useRef<number | null>(null);
  const remoteAudioRef = useRef<HTMLAudioElement | null>(null);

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

  const stopLiveVoice = useCallback(
    (notifyServer = true) => {
      if (rafRef.current !== null && typeof window !== "undefined") {
        window.cancelAnimationFrame(rafRef.current);
        rafRef.current = null;
      }
      const sidToClose = liveSessionIdRef.current;
      liveSessionIdRef.current = null;
      if (notifyServer && sidToClose) {
        void fetch(`/voice/api/sessions/${encodeURIComponent(sidToClose)}/end`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "x-tr-request": "1",
          },
          credentials: "same-origin",
          keepalive: true,
          body: JSON.stringify({ partial: false }),
        }).catch(() => undefined);
      }
      if (dcRef.current) {
        try {
          dcRef.current.close();
        } catch {
          // Ignore close error
        }
        dcRef.current = null;
      }
      if (pcRef.current) {
        pcRef.current.close();
        pcRef.current = null;
      }
      if (localStreamRef.current) {
        for (const track of localStreamRef.current.getTracks()) {
          track.stop();
        }
        localStreamRef.current = null;
      }
      if (audioCtxRef.current) {
        void audioCtxRef.current.close().catch(() => undefined);
        audioCtxRef.current = null;
      }
      micAnalyserRef.current = null;
      remoteAnalyserRef.current = null;
      if (remoteAudioRef.current) {
        remoteAudioRef.current.srcObject = null;
      }
      setLiveAudioLevel(0);
      setLiveConnected(false);
      setLiveConnecting(false);
      setLiveSessionId(null);
      setOrbState("idle");
      setListeningState("off");
      setPipelineStage("idle");
      setPipelineMessage(
        "Live session ended. Tap Go Live anytime to resume hands-free voice."
      );
    },
    []
  );

  useEffect(() => {
    const engine = new OfflineWakeWordEngine({
      onListeningStateChange: (next) => setListeningState(next),
      onStatusChange: (status) => setWakeEngineStatus(status),
      onFallback: (reason) => setWakeFallbackNote(reason),
      onWake: () => setOrbState("listening"),
    });
    detectorRef.current = engine;
    const handlePageHide = () => stopLiveVoice(true);
    window.addEventListener("pagehide", handlePageHide);
    return () => {
      window.removeEventListener("pagehide", handlePageHide);
      engine.stop();
      stopLiveVoice(true);
      if (slowPollTimerRef.current !== null) {
        window.clearTimeout(slowPollTimerRef.current);
      }
    };
  }, [stopLiveVoice]);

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

  const handleLiveEvent = useCallback((evt: LiveDataChannelEvent) => {
    switch (evt.type) {
      case "live-status": {
        if (evt.model) setLiveModelBadge(evt.model);
        if (evt.stt_ready === false || evt.tts_ready === false) {
          setStatusMsg(
            "Connected to Live Voice! Local Whisper/Kokoro weights are still being provisioned—typed messages in this live session still stream in real time."
          );
        }
        break;
      }
      case "user-started-speaking":
        setOrbState("listening");
        setPipelineMode("jarvis-voice");
        setPipelineStage("input");
        setPipelineMessage("Listening to you live (speak naturally—barge-in enabled)...");
        break;
      case "user-stopped-speaking":
        setOrbState("thinking");
        setPipelineStage("retrieving");
        setPipelineMessage("Transcribing speech locally with Faster-Whisper...");
        break;
      case "bot-thinking":
        setOrbState("thinking");
        setPipelineStage("answering");
        setPipelineMessage("Jarvis is streaming a reply on local RTX 3060...");
        break;
      case "bot-started-speaking":
        setOrbState("speaking");
        setPipelineStage("speaking");
        setPipelineMessage("Jarvis is speaking live — start talking anytime to interrupt");
        break;
      case "bot-stopped-speaking":
        setOrbState("listening");
        setPipelineStage("input");
        setPipelineMessage("Listening hands-free — talk whenever you're ready");
        break;
      case "user-transcription":
        if (evt.text) {
          const spokenText = evt.text;
          setTurns((prev) => [
            ...prev,
            {
              id: `live-me-${Date.now()}-${prev.length}`,
              role: "me",
              viaVoice: true,
              text: spokenText,
              at: new Date().toLocaleTimeString(),
            },
          ]);
        }
        break;
      case "bot-transcription":
        if (evt.text) {
          const replyText = evt.text;
          setTurns((prev) => [
            ...prev,
            {
              id: `live-jarvis-${Date.now()}-${prev.length}`,
              role: "jarvis",
              text: replyText,
              at: new Date().toLocaleTimeString(),
            },
          ]);
        }
        break;
      case "live-diagram":
        if (evt.code) {
          setLiveDiagramCode(evt.code);
        }
        break;
    }
  }, []);

  const startLiveVoice = useCallback(async () => {
    if (isMuted || liveConnected || liveConnecting) return;
    setError(null);
    setStatusMsg(null);
    setLiveConnecting(true);
    setPipelineMode("jarvis-voice");
    setPipelineStage("input");
    setPipelineMessage("Opening local WebRTC live voice stream over Tailscale...");

    try {
      if (
        typeof navigator === "undefined" ||
        !navigator.mediaDevices?.getUserMedia
      ) {
        throw new Error("Microphone capture is not supported in this browser.");
      }
      if (typeof RTCPeerConnection === "undefined") {
        throw new Error("WebRTC is not supported in this browser.");
      }

      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      localStreamRef.current = stream;

      if (typeof AudioContext !== "undefined") {
        const ctx = new AudioContext();
        audioCtxRef.current = ctx;
        const micSource = ctx.createMediaStreamSource(stream);
        const micAnalyser = ctx.createAnalyser();
        micAnalyser.fftSize = 256;
        micSource.connect(micAnalyser);
        micAnalyserRef.current = micAnalyser;

        const tick = () => {
          const m = levelFromAnalyser(micAnalyserRef.current);
          const r = levelFromAnalyser(remoteAnalyserRef.current);
          setLiveAudioLevel(Math.max(m, r));
          rafRef.current = window.requestAnimationFrame(tick);
        };
        rafRef.current = window.requestAnimationFrame(tick);
      }

      // Strictly zero external STUN/TURN servers (direct Tailscale host connection).
      const pc = new RTCPeerConnection({ iceServers: [] });
      pcRef.current = pc;

      for (const track of stream.getAudioTracks()) {
        pc.addTrack(track, stream);
      }

      const attachChannel = (channel: RTCDataChannel) => {
        dcRef.current = channel;
        channel.onmessage = (msg) => {
          if (typeof msg.data !== "string") return;
          try {
            const parsed = JSON.parse(msg.data) as LiveDataChannelEvent;
            if (parsed && typeof parsed.type === "string") {
              handleLiveEvent(parsed);
            }
          } catch {
            // Ignore malformed messages
          }
        };
      };

      const dc = pc.createDataChannel("pipecat");
      attachChannel(dc);
      pc.ondatachannel = (ev) => attachChannel(ev.channel);

      pc.ontrack = (ev) => {
        const remoteStream =
          ev.streams[0] ?? (ev.track ? new MediaStream([ev.track]) : null);
        if (!remoteStream) return;
        if (remoteAudioRef.current) {
          remoteAudioRef.current.srcObject = remoteStream;
          remoteAudioRef.current.muted = isMuted;
          void remoteAudioRef.current.play().catch(() => undefined);
        }
        if (audioCtxRef.current) {
          const remoteSrc =
            audioCtxRef.current.createMediaStreamSource(remoteStream);
          const remoteAnalyser = audioCtxRef.current.createAnalyser();
          remoteAnalyser.fftSize = 256;
          remoteSrc.connect(remoteAnalyser);
          remoteAnalyserRef.current = remoteAnalyser;
        }
      };

      pc.onconnectionstatechange = () => {
        if (
          pc.connectionState === "failed" ||
          pc.connectionState === "closed"
        ) {
          stopLiveVoice(false);
        }
      };

      const offer = await pc.createOffer();
      await pc.setLocalDescription(offer);

      // Brief wait for local host ICE candidates before posting SDP offer
      if (pc.iceGatheringState !== "complete") {
        await new Promise<void>((resolve) => {
          const done = () => {
            pc.removeEventListener("icegatheringstatechange", onChange);
            window.clearTimeout(timer);
            resolve();
          };
          const onChange = () => {
            if (pc.iceGatheringState === "complete") done();
          };
          const timer = window.setTimeout(done, 1500);
          pc.addEventListener("icegatheringstatechange", onChange);
        });
      }

      const abortController = new AbortController();
      const timeoutId = window.setTimeout(
        () => abortController.abort(),
        OFFER_TIMEOUT_MS
      );

      let response: Response;
      try {
        const headers: Record<string, string> = {
          "Content-Type": "application/json",
          "x-tr-request": "1",
        };
        const tabSession = getTabSessionId();
        if (tabSession) headers["x-tr-session"] = tabSession;

        response = await fetch("/voice/api/offer", {
          method: "POST",
          headers,
          credentials: "same-origin",
          signal: abortController.signal,
          body: JSON.stringify({
            sdp: pc.localDescription?.sdp ?? offer.sdp,
            type: pc.localDescription?.type ?? offer.type,
            jarvis: true,
            brief: {
              mode: "conversation",
              questions: [],
              facts: [],
              stories: [],
              passage: null,
            },
          }),
        });
      } finally {
        window.clearTimeout(timeoutId);
      }

      if (response.status === 409) {
        throw new Error("Jarvis live voice is already active on another device.");
      }
      if (!response.ok) {
        throw new Error(
          `Live voice signalling unavailable (${response.status}). Make sure voice-live is running and Tailscale Serve maps /voice/api.`
        );
      }

      const answer = (await response.json()) as RTCSessionDescriptionInit & {
        session_id?: string;
      };
      if (!answer?.sdp || !answer?.type) {
        throw new Error("Voice server returned an invalid WebRTC SDP answer.");
      }

      await pc.setRemoteDescription(answer);
      liveSessionIdRef.current = answer.session_id ?? null;
      setLiveSessionId(answer.session_id ?? null);
      setLiveConnected(true);
      setLiveConnecting(false);
      setOrbState("listening");
      setListeningState("stream");
      setPipelineStage("input");
      setPipelineMessage(
        "Live! Talk naturally—Jarvis detects when you pause and supports instant barge-in."
      );
      setStatusMsg(
        "Connected to Live Voice over Tailscale WebRTC. Start speaking anytime!"
      );
    } catch (err) {
      stopLiveVoice(false);
      const isAbort = err instanceof Error && err.name === "AbortError";
      setPipelineStage("error");
      setError(
        isAbort
          ? "The server is off or in Windows right now, so Jarvis Live isn't available."
          : err instanceof Error
            ? err.message
            : "Failed to connect live voice session."
      );
    }
  }, [handleLiveEvent, isMuted, liveConnected, liveConnecting, stopLiveVoice]);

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
    if (localStreamRef.current) {
      for (const track of localStreamRef.current.getAudioTracks()) {
        track.enabled = !nextMuted;
      }
    }
    if (remoteAudioRef.current) {
      remoteAudioRef.current.muted = nextMuted;
    }
    if (nextMuted) {
      detectorRef.current?.stop();
      if (!liveConnected) {
        setListeningState("off");
        setOrbState("idle");
      }
    } else if (wakeEnabled && !liveConnected) {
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
    setError(null);
    try {
      await apiFetch(`/api/jarvis/sessions/${sessionId}/end`, {
        method: "POST",
      });
      setStatusMsg(`Session #${sessionId} ended.`);
      setSessionId(null);
      setVoiceTicket(null);
      if (!liveConnected) {
        setOrbState("idle");
        setPipelineStage("idle");
      }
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
          setPipelineStage("error");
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
            setPipelineStage("completed");
            setPipelineMessage("Jarvis reply received.");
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
    [handleReplyTicket, loadWrites]
  );

  const sendTurn = async (e: React.FormEvent) => {
    e.preventDefault();
    const text = transcriptInput.trim();
    if (!text || busy) return;

    // If Live WebRTC is active, send directly over the DataChannel so Jarvis replies aloud live!
    if (liveConnected && dcRef.current && dcRef.current.readyState === "open") {
      setTranscriptInput("");
      setTurns((prev) => [
        ...prev,
        {
          id: `live-text-me-${Date.now()}`,
          role: "me",
          text,
          at: new Date().toLocaleTimeString(),
        },
      ]);
      setOrbState("thinking");
      setPipelineStage("answering");
      setPipelineMessage("Jarvis is answering your live message aloud...");
      dcRef.current.send(JSON.stringify({ type: "user-text", text }));
      return;
    }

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
    if (isMuted) return;
    if (liveConnected) {
      stopLiveVoice(true);
    } else if (!liveConnecting) {
      void startLiveVoice();
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Jarvis Live"
        subtitle="Real-time hands-free WebRTC voice conversation with instant barge-in, live captions, interactive diagrams, and 100% local RTX 3060 execution."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Link
              href="/voice/live"
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700/70 bg-slate-900/70 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-cyan-400/50"
            >
              <Mic className="h-3.5 w-3.5 text-cyan-300" />
              Practice Modes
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

      {/* Midnight Aurora Real-Time WebRTC Orb Stage */}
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
            {liveConnected && (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-cyan-400/40 bg-cyan-500/15 px-2.5 py-0.5 font-mono text-xs text-cyan-200">
                <span className="h-2 w-2 animate-ping rounded-full bg-cyan-300" />
                Live WebRTC {liveModelBadge ? `· ${liveModelBadge}` : ""}
              </span>
            )}
            {sessionId !== null && (
              <span className="rounded-full border border-emerald-400/35 bg-emerald-500/15 px-2.5 py-0.5 font-mono text-xs text-emerald-300">
                Text Session #{sessionId}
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
                className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700/80 bg-slate-900/75 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-cyan-400/45"
              >
                <Play className="h-3.5 w-3.5 text-emerald-400" />
                Start Session
              </button>
            ) : (
              <button
                type="button"
                onClick={() => void endSession()}
                className="inline-flex items-center gap-1.5 rounded-xl border border-rose-400/45 bg-rose-950/45 px-3 py-1.5 text-xs font-semibold text-rose-200 hover:bg-rose-900/50"
              >
                <Square className="h-3.5 w-3.5" />
                End Session
              </button>
            )}
          </div>
        </div>

        <Orb
          state={orbState}
          audioLevel={liveConnected ? liveAudioLevel : 0}
          size={124}
          label={
            liveConnected
              ? "End live voice conversation"
              : "Go Live — start real-time voice conversation with Jarvis"
          }
          onClick={handleOrbClick}
        />

        {/* Primary Gemini-Live Style Continuous Voice Controls */}
        <div className="flex flex-col items-center gap-3 text-center">
          <div className="font-mono text-xs uppercase tracking-widest text-cyan-300">
            {liveConnected
              ? `Live · ${orbState}`
              : liveConnecting
                ? "Connecting WebRTC..."
                : `Status: ${orbState}`}
          </div>

          {liveConnected && (
            <div className="flex h-7 items-end gap-1" aria-hidden="true">
              {[0.35, 0.7, 1.0, 0.85, 0.6, 0.92, 0.45, 0.75, 0.4].map((w, i) => (
                <span
                  key={i}
                  className="w-1.5 rounded-full bg-gradient-to-t from-cyan-400 via-indigo-400 to-emerald-300 transition-all duration-75"
                  style={{
                    height: `${Math.max(18, Math.min(100, Math.round((0.12 + liveAudioLevel * w) * 100)))}%`,
                  }}
                />
              ))}
            </div>
          )}

          <div className="flex flex-wrap items-center justify-center gap-3">
            {!liveConnected ? (
              <button
                type="button"
                disabled={isMuted || liveConnecting}
                onClick={() => void startLiveVoice()}
                className="aurora-btn-primary inline-flex items-center gap-2 rounded-2xl px-6 py-3 text-sm disabled:opacity-40"
              >
                <Radio className="h-4 w-4" />
                {liveConnecting ? "Connecting Live Voice..." : "Go Live (Real-Time Voice)"}
              </button>
            ) : (
              <button
                type="button"
                onClick={() => stopLiveVoice(true)}
                className="inline-flex items-center gap-2 rounded-2xl border border-rose-400/50 bg-rose-500/20 px-6 py-3 text-sm font-semibold text-rose-100 shadow-lg hover:bg-rose-500/30"
              >
                <PhoneOff className="h-4 w-4" />
                End Live Call
              </button>
            )}
          </div>

          <p className="max-w-lg text-xs text-slate-300/85">
            {isMuted
              ? "Microphone and audio output are muted."
              : liveConnected
                ? "Hands-free continuous WebRTC stream active over Tailscale. Talk naturally—pause when done, or speak mid-sentence to interrupt Jarvis."
                : "One tap starts continuous real-time conversation (no clips, no time limit) running 100% locally on your TUF RTX 3060."}
          </p>
        </div>

        <audio ref={remoteAudioRef} autoPlay playsInline className="hidden" />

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

      {/* Live Visual Diagram Panel when Jarvis draws an explanation while talking */}
      {liveDiagramCode && (
        <section className="aurora-panel p-4">
          <div className="mb-1 flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wider text-cyan-300">
              Live Explanation Diagram
            </span>
            <button
              type="button"
              onClick={() => setLiveDiagramCode(null)}
              className="font-mono text-[11px] text-slate-400 hover:text-slate-200"
            >
              Clear
            </button>
          </div>
          <InteractiveDiagram code={liveDiagramCode} />
        </section>
      )}

      {/* Live Execution Pipeline Diagram */}
      <LivePipelineGraph
        mode={pipelineMode}
        stage={pipelineStage}
        active={liveConnected || liveConnecting || busy || orbState === "thinking" || orbState === "speaking"}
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

      {/* Hybrid Text / Live Message Composer */}
      <form onSubmit={sendTurn} className="aurora-panel space-y-3 p-4 sm:p-5">
        <label htmlFor="jarvis-turn" className="block text-xs font-semibold text-slate-300">
          {liveConnected
            ? "Send a message inside this live call (Jarvis will answer aloud)"
            : "Or type a command to Jarvis"}
        </label>
        <div className="flex flex-col gap-2.5 sm:flex-row">
          <input
            id="jarvis-turn"
            type="text"
            value={transcriptInput}
            onChange={(e) => setTranscriptInput(e.target.value)}
            placeholder={
              liveConnected
                ? "Ask Jarvis to draw a diagram or explain something live..."
                : "Ask Jarvis about today's plan, syllabus, vault notes, or system status..."
            }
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

      {/* Live Captions & Transcript with Diagram-Capable Streamdown */}
      <section className="aurora-panel space-y-3.5 p-5">
        <div className="flex items-center gap-2 border-b border-slate-800/80 pb-3 text-xs font-semibold uppercase tracking-wider text-slate-300">
          <Terminal className="h-4 w-4 text-cyan-300" />
          <span>Live Captions &amp; Transcript</span>
        </div>

        {turns.length === 0 ? (
          <p className="text-sm text-slate-400">
            No turns yet. Tap Go Live above to start a real-time conversation with Jarvis, or type a message below.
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
                  <span>{turn.at}</span>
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
