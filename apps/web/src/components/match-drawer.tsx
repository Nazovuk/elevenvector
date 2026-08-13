"use client";

import type { ReactNode } from "react";
import { useEffect, useRef } from "react";
import { useRouter } from "next/navigation";

export function MatchDrawer({ children, fixtureId, title }: { children: ReactNode; fixtureId: string; title: string }) {
  const router = useRouter();
  const dialog = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    const previousOverflow = document.body.style.overflow;
    const background = document.querySelector<HTMLElement>(".product-shell");
    document.body.style.overflow = "hidden";
    background?.setAttribute("inert", "");
    element.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        router.back();
        return;
      }
      if (event.key !== "Tab") return;
      const focusable = [...element.querySelectorAll<HTMLElement>('a[href],button:not([disabled]),summary,[tabindex]:not([tabindex="-1"])')];
      if (!focusable.length) return;
      const first = focusable[0];
      const last = focusable.at(-1)!;
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    };
    element.addEventListener("keydown", onKeyDown);
    return () => {
      element.removeEventListener("keydown", onKeyDown);
      document.body.style.overflow = previousOverflow;
      background?.removeAttribute("inert");
      requestAnimationFrame(() => document.getElementById(`fixture-${fixtureId}`)?.querySelector<HTMLElement>("a")?.focus({ preventScroll: true }));
    };
  }, [fixtureId, router]);

  return <div className="drawer-layer">
    <button className="drawer-backdrop" aria-label="Close match intelligence" onClick={() => router.back()} />
    <div className="match-drawer" role="dialog" aria-modal="true" aria-label={title} tabIndex={-1} ref={dialog}>
      <div className="drawer-toolbar"><span>Match intelligence</span><button type="button" onClick={() => router.back()} aria-label="Close match intelligence">Close <b aria-hidden="true">×</b></button></div>
      {children}
    </div>
  </div>;
}
