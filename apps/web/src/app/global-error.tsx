"use client";

export default function GlobalError({ reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return <html lang="en"><body><main className="error-screen"><h1>ElevenVector shell unavailable</h1><p>The read-only product boundary failed safely. No provider call or mutation was performed.</p><button type="button" onClick={reset}>Retry</button></main></body></html>;
}
