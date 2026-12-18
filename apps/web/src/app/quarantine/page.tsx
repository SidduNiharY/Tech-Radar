"use client";

import React from "react";
import { QuarantinePanel } from "@/components/security/quarantine-panel";
import { PageHeader } from "@/components/ui/state-panels";

export default function QuarantinePage(): React.JSX.Element {
  return (
    <div className="space-y-6">
      <PageHeader
        title="Quarantine"
        subtitle="Inspect held files from the intake gateway and release or delete with one-time confirmation tickets."
      />
      <QuarantinePanel />
    </div>
  );
}
