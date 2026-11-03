"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const secondary = [
  ["Watchlist", "/watchlist"],
  ["Owner access", "/owner"],
  ["System & data", "/system"],
  ["Usage & cost", "/cost"],
  ["Decision audit", "/decisions"],
  ["Market monitor", "/markets"],
] as const;

export function ShellNavigation({ degraded }: { degraded: boolean }) {
  const pathname = usePathname();
  return <div className="shell-navigation">
    <nav className="primary-navigation" aria-label="Primary navigation">
      <Link href="/" aria-current={pathname === "/" ? "page" : undefined}>Today</Link>
      <Link href="/weekly" aria-current={pathname === "/weekly" ? "page" : undefined}>Weekly</Link>
      <Link href="/performance" aria-current={pathname === "/performance" ? "page" : undefined}>Performance</Link>
    </nav>
    <details className="secondary-menu">
      <summary aria-label="Open secondary navigation">More{degraded ? <i aria-label="System needs attention" /> : null}</summary>
      <nav aria-label="Secondary navigation">
        {secondary.map(([label, href]) => <Link href={href} key={href} aria-current={pathname === href ? "page" : undefined}>{label}</Link>)}
      </nav>
    </details>
  </div>;
}
