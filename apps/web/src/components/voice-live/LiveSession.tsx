"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { Play, Square } from "lucide-react";
import { apiFetch, getTabSessionId } from "@/lib/api/client";
import { levelFromAnalyser } from "@/lib/audio-levels";
import { ErrorState } from "@/components/ui/state-panels";
import { Captions, type CaptionEntry } from "./Captions";
import { ModePicker, type VoiceLiveMode } from "./ModePicker";
import { OrbView, type LiveOrbState } from "./OrbView";
import { ReadAloud, type ReadAloudWordTiming } from "./ReadAloud";
import { ShadowingChart, type PitchPoint } from "./ShadowingChart";

export interface SessionBrief {
  mode: VoiceLiveMode;
  questions: string[];
  facts: string[];
  stories: string[];
  passage: string | null;
}

export interface LiveTransportEvent {
  type:
    | "bot-started-speaking"
    | "bot-stopped-speaking"
    | "user-started-speaking"
    | "user-stopped-speaking"
    | "bot-thinking"
    | "user-transcription"
    | "bot-transcription"
    | "word-timings"
    | "shadowing-pitch"
    | "passage";
  text?: string;
  final?: boolean;
  words?: ReadAloudWordTiming[];
  currentTimeS?: number;
  userPitch?: PitchPoint[];
  coachPitch?: PitchPoint[];
  passage?: string | null;
}

const OFFER_TIMEOUT_MS = 5000;

function isLoopbackMockEnabled(): boolean {
  if (typeof window === "undefined") return false;
  const host = window.location.hostname;
  if (host !== "127.0.0.1" && host !== "localhost") {
    return false;
  }
  const params = new URLSearchParams(window.location.search);
  return params.get("mock") === "1";
}

export function LiveSession(): React.JSX.Element {
  const [mode, setMode] = useState<VoiceLiveMode>("conversation");
  const [orbState, setOrbState] = useState<LiveOrbState>("idle");
  const [connected, setConnected] = useState(false);
  const [connecting, setConnecting] = useState(false);
  const [micLevel, setMicLevel] = useState(0);
  const [remoteLevel, setRemoteLevel] = useState(0);
  const [captions, setCaptions] = useState<CaptionEntry[]>([]);
  const [brief, setBrief] = useState<SessionBrief | null>(null);
  const [wordTimings, setWordTimings] = useState<ReadAloudWordTiming[]>([]);
  const [currentTimeS, setCurrentTimeS] = useState<number | null>(null);
  const [userPitch, setUserPitch] = useState<PitchPoint[]>([]);
  const [coachPitch, setCoachPitch] = useState<PitchPoint[]>([]);
  const [error, setError] = useState<string | null>(null);

  const pcRef = useRef<RTCPeerConnection | null>(null);
  const localStreamRef = useRef<MediaStream | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const micAnalyserRef = useRef<AnalyserNode | null>(null);
  const remoteAnalyserRef = useRef<AnalyserNode | null>(null);
  const rafRef = useRef<number | null>(null);
  const remoteAudioRef = useRef<HTMLAudioElement | null>(null);
  const mockCleanupRef = useRef<(() => void) | null>(null);

  const handleTransportEvent = useCallback((evt: LiveTransportEvent) => {
    switch (evt.type) {
      case "bot-started-speaking":
        setOrbState("talking");
        break;
      case "bot-stopped-speaking":
        setOrbState("listening");
        break;
      case "user-started-speaking":
        setOrbState("listening");
        break;
      case "user-stopped-speaking":
      case "bot-thinking":
        setOrbState("thinking");
        break;
      case "user-transcription":
        if (evt.text) {
          const text = evt.text;
          setCaptions((prev) => [
            ...prev,
            {
              id: `u-${Date.now()}-${prev.length}`,
              speaker: "user",
              text,
              final: evt.final ?? true,
            },
          ]);
        }
        break;
      case "bot-transcription":
        if (evt.text) {
          const text = evt.text;
          setCaptions((prev) => [
            ...prev,
            {
              id: `c-${Date.now()}-${prev.length}`,
              speaker: "coach",
              text,
              final: evt.final ?? true,
            },
          ]);
        }
        break;
      case "word-timings":
        if (Array.isArray(evt.words)) {
          setWordTimings(evt.words);
        }
        if (typeof evt.currentTimeS === "number") {
          setCurrentTimeS(evt.currentTimeS);
        }
        break;
      case "shadowing-pitch":
        if (Array.isArray(evt.userPitch)) {
          setUserPitch(evt.userPitch);
        }
        if (Array.isArray(evt.coachPitch)) {
          setCoachPitch(evt.coachPitch);
        }
        break;
      case "passage":
        setBrief((prev) => ({
          mode: prev?.mode ?? "read_aloud",
          questions: prev?.questions ?? [],
          facts: prev?.facts ?? [],
          stories: prev?.stories ?? [],
          passage: evt.passage ?? null,
        }));
        break;
    }
  }, []);

  const stopSession = useCallback(() => {
    if (rafRef.current !== null && typeof window !== "undefined") {
      window.cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    if (mockCleanupRef.current) {
      mockCleanupRef.current();
      mockCleanupRef.current = null;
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
    setMicLevel(0);
    setRemoteLevel(0);
    setConnected(false);
    setConnecting(false);
    setOrbState("idle");
  }, []);

  useEffect(() => {
    return () => {
      stopSession();
    };
  }, [stopSession]);

  const startLevelLoop = useCallback(() => {
    const tick = () => {
      setMicLevel(levelFromAnalyser(micAnalyserRef.current));
      setRemoteLevel(levelFromAnalyser(remoteAnalyserRef.current));
      rafRef.current = window.requestAnimationFrame(tick);
    };
    rafRef.current = window.requestAnimationFrame(tick);
  }, []);

  const loadSessionBrief = useCallback(
    async (selectedMode: VoiceLiveMode): Promise<SessionBrief> => {
      try {
        const fetched = await apiFetch<SessionBrief>(
          `/api/voice/live/brief?mode=${encodeURIComponent(selectedMode)}`
        );
        if (fetched && typeof fetched === "object") {
          setBrief(fetched);
          return fetched;
        }
      } catch {
        // Keep brief empty and honest if backend brief endpoint has no rows or is offline
      }
      const emptyBrief: SessionBrief = {
        mode: selectedMode,
        questions: [],
        facts: [],
        stories: [],
        passage: null,
      };
      setBrief(emptyBrief);
      return emptyBrief;
    },
    []
  );

  const startSession = useCallback(async () => {
    if (connected || connecting) return;
    setError(null);
    setConnecting(true);
    setCaptions([]);
    setWordTimings([]);
    setCurrentTimeS(null);

    try {
      // getUserMedia is requested ONLY here inside LiveSession on explicit user click (SEC-28 / Phase 9).
      if (
        typeof navigator === "undefined" ||
        !navigator.mediaDevices ||
        typeof navigator.mediaDevices.getUserMedia !== "function"
      ) {
        throw new Error("Microphone capture is not supported in this browser.");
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
        startLevelLoop();
      }

      if (isLoopbackMockEnabled()) {
        const listener = (event: Event) => {
          const custom = event as CustomEvent<LiveTransportEvent>;
          if (custom.detail && typeof custom.detail.type === "string") {
            handleTransportEvent(custom.detail);
          }
        };
        window.addEventListener("tr:voice-live-event", listener);
        mockCleanupRef.current = () => {
          window.removeEventListener("tr:voice-live-event", listener);
        };
        setBrief({
          mode,
          questions: [],
          facts: [],
          stories: [],
          passage: null,
        });
        setConnected(true);
        setConnecting(false);
        setOrbState("listening");
        return;
      }

      const activeBrief = await loadSessionBrief(mode);

      if (typeof RTCPeerConnection === "undefined") {
        throw new Error("WebRTC is not supported in this browser.");
      }

      // Strictly zero external STUN/TURN servers (same-origin / Tailscale tailnet only).
      const pc = new RTCPeerConnection({ iceServers: [] });
      pcRef.current = pc;

      for (const track of stream.getAudioTracks()) {
        pc.addTrack(track, stream);
      }

      const attachDataChannel = (channel: RTCDataChannel) => {
        channel.onmessage = (msg) => {
          if (typeof msg.data !== "string") return;
          try {
            const parsed = JSON.parse(msg.data) as LiveTransportEvent;
            if (parsed && typeof parsed.type === "string") {
              handleTransportEvent(parsed);
            }
          } catch {
            // Ignore malformed non-JSON transport messages
          }
        };
      };

      const dc = pc.createDataChannel("pipecat");
      attachDataChannel(dc);
      pc.ondatachannel = (ev) => attachDataChannel(ev.channel);

      pc.ontrack = (ev) => {
        const [remoteStream] = ev.streams;
        if (!remoteStream) return;
        if (remoteAudioRef.current) {
          remoteAudioRef.current.srcObject = remoteStream;
        }
        if (audioCtxRef.current) {
          const remoteSource =
            audioCtxRef.current.createMediaStreamSource(remoteStream);
          const remoteAnalyser = audioCtxRef.current.createAnalyser();
          remoteAnalyser.fftSize = 256;
          remoteSource.connect(remoteAnalyser);
          remoteAnalyserRef.current = remoteAnalyser;
        }
      };

      pc.onconnectionstatechange = () => {
        if (
          pc.connectionState === "disconnected" ||
          pc.connectionState === "failed" ||
          pc.connectionState === "closed"
        ) {
          stopSession();
        }
      };

      const offer = await pc.createOffer();
      await pc.setLocalDescription(offer);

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
        if (tabSession) {
          headers["x-tr-session"] = tabSession;
        }
        response = await fetch("/voice/api/offer", {
          method: "POST",
          headers,
          credentials: "same-origin",
          signal: abortController.signal,
          body: JSON.stringify({
            sdp: pc.localDescription?.sdp ?? offer.sdp,
            type: pc.localDescription?.type ?? offer.type,
            brief: activeBrief,
          }),
        });
      } finally {
        window.clearTimeout(timeoutId);
      }

      if (response.status === 409) {
        throw new Error("Live voice coach is already active on another device.");
      }
      if (!response.ok) {
        throw new Error(
          `Voice coach signalling unavailable (${response.status}). Ensure voice-live is running.`
        );
      }

      const answer = (await response.json()) as RTCSessionDescriptionInit;
      if (!answer?.sdp || !answer?.type) {
        throw new Error("Voice coach returned an invalid WebRTC SDP answer.");
      }

      await pc.setRemoteDescription(answer);
      setConnected(true);
      setConnecting(false);
      setOrbState("listening");
    } catch (err) {
      stopSession();
      const isAbort = err instanceof Error && err.name === "AbortError";
      setError(
        isAbort
          ? "The server is off or in Windows right now, so Live Voice isn't available."
          : err instanceof Error
            ? err.message
            : "Failed to start live voice session."
      );
    }
  }, [
    connected,
    connecting,
    handleTransportEvent,
    loadSessionBrief,
    mode,
    startLevelLoop,
    stopSession,
  ]);

  return (
    <div className="space-y-6">
      {error && <ErrorState message={error} />}

      <ModePicker
        mode={mode}
        disabled={connected || connecting}
        onChange={setMode}
      />

      {/* Orb + Session Controls */}
      <section
        aria-label="Live voice session controls"
        className="obsidian-panel flex flex-col items-center gap-5 p-6"
      >
        <OrbView
          state={orbState}
          micLevel={micLevel}
          remoteLevel={remoteLevel}
        />

        <div className="text-center">
          <div className="font-mono text-xs uppercase tracking-widest text-zinc-300">
            Session State: {orbState}
          </div>
          <p className="mt-1 text-xs text-zinc-400">
            {connected
              ? "Connected over Tailscale WebRTC. Corrections come after the session ends."
              : "Choose a practice mode above and press Start to activate your microphone."}
          </p>
        </div>

        <div className="flex flex-wrap items-center justify-center gap-3">
          {!connected ? (
            <button
              type="button"
              disabled={connecting}
              onClick={() => void startSession()}
              className="inline-flex items-center gap-2 rounded-xl bg-emerald-500 px-5 py-2.5 font-mono text-xs font-semibold text-zinc-950 transition-colors hover:bg-emerald-400 disabled:opacity-50"
            >
              <Play className="h-4 w-4" />
              {connecting ? "Connecting..." : "Start"}
            </button>
          ) : (
            <button
              type="button"
              onClick={stopSession}
              className="inline-flex items-center gap-2 rounded-xl border border-rose-500/50 bg-rose-950/50 px-5 py-2.5 font-mono text-xs font-semibold text-rose-200 transition-colors hover:bg-rose-900/50"
            >
              <Square className="h-4 w-4" />
              Stop
            </button>
          )}
        </div>

        <audio ref={remoteAudioRef} autoPlay playsInline className="hidden" />
      </section>

      {mode === "read_aloud" && (
        <ReadAloud
          passage={brief?.passage ?? null}
          wordTimings={wordTimings}
          currentTimeS={currentTimeS}
        />
      )}

      {mode === "shadowing" && (
        <ShadowingChart userPitch={userPitch} coachPitch={coachPitch} />
      )}

      <Captions entries={captions} />
    </div>
  );
}

export default LiveSession;
