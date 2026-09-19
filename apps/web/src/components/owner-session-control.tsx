"use client";

import { signIn, signOut } from "next-auth/react";
import { useTransition } from "react";

export function OwnerSessionControl({ authenticated }: { authenticated: boolean }) {
  const [pending, startTransition] = useTransition();
  if (authenticated) {
    return <button type="button" disabled={pending} onClick={() => startTransition(() => { void signOut({ callbackUrl: "/" }); })}>{pending ? "Signing out…" : "Sign out"}</button>;
  }
  return <button type="button" disabled={pending} onClick={() => startTransition(() => { void signIn("github", { callbackUrl: "/owner" }); })}>{pending ? "Opening GitHub…" : "Sign in with GitHub"}</button>;
}
