import Link from "next/link";
import type { ReactNode } from "react";

import { ShellNavigation } from "@/components/shell-navigation";
import type { SystemStatus } from "@/lib/types";

export function ProductShell({ children, system }: { children: ReactNode; system: Pick<SystemStatus, "databaseState"> }) {
  const degraded = system.databaseState !== "CONNECTED";
  return <div className="product-shell">
    <header className="topbar">
      <Link href="/" className="wordmark" aria-label="ElevenVector Today">
        <span className="brand-mark" aria-hidden="true"><i /><i /><i /></span>
        <span>Eleven<span>Vector</span></span>
      </Link>
      <ShellNavigation degraded={degraded} />
    </header>
    <main>{children}</main>
    <footer><span>ElevenVector decision intelligence</span><span>Read-only persisted evidence · Europe/London</span></footer>
  </div>;
}
