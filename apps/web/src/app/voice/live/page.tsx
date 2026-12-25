import Link from "next/link";
import React from "react";
import { ArrowLeft, Radio } from "lucide-react";
import { PageHeader } from "@/components/ui/state-panels";
import { LiveSession } from "@/components/voice-live/LiveSession";

export default function VoiceLivePage(): React.JSX.Element {
  return (
    <div className="space-y-6">
      <PageHeader
        title="Live Voice Coach"
        subtitle="Real-time WebRTC speaking practice, interview panels, read-aloud timing, and shadowing contours."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Link
              href="/voice"
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 font-mono text-xs text-zinc-200 hover:border-zinc-700"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              Coaching Reports
            </Link>
            <Link
              href="/jarvis"
              className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-950/40 px-3 py-1.5 font-mono text-xs text-indigo-200 hover:bg-indigo-900/40"
            >
              <Radio className="h-3.5 w-3.5" />
              Jarvis Assistant
            </Link>
          </div>
        }
      />

      <LiveSession />
    </div>
  );
}
