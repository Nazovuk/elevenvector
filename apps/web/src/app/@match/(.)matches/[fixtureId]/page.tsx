import { notFound } from "next/navigation";

import { MatchDrawer } from "@/components/match-drawer";
import { MatchIntelligence } from "@/components/match-intelligence";

export const dynamic = "force-dynamic";

export default async function InterceptedMatchPage({ params, searchParams }: {
  params: Promise<{ fixtureId: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { fixtureId } = await params;
  if (!/^[0-9a-f-]{36}$/i.test(fixtureId)) notFound();
  return <MatchDrawer fixtureId={fixtureId} title="Match intelligence"><MatchIntelligence fixtureId={fixtureId} searchParams={await searchParams} embedded /></MatchDrawer>;
}
