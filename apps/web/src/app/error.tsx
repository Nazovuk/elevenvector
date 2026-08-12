"use client";

export default function ErrorView({ reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return <div className="error-screen"><p className="eyebrow">Read boundary</p><h1>Persisted state could not be displayed</h1><p>The internal interface has stopped at the safe read boundary. No provider request or mutation was attempted.</p><button type="button" onClick={reset}>Try the read again</button></div>;
}
