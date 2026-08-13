import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { MatchIntelligence } from "@/components/match-intelligence";

export const dynamic = "force-dynamic";
type Props = { params: Promise<{ fixtureId: string }>; searchParams: Promise<Record<string, string | string[] | undefined>> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { fixtureId } = await params;
  return { title: `Match ${fixtureId.slice(0, 8)}` };
}

export default async function MatchPage({ params, searchParams }: Props) {
  const { fixtureId } = await params;
  if (!/^[0-9a-f-]{36}$/i.test(fixtureId)) notFound();
  return <MatchIntelligence fixtureId={fixtureId} searchParams={await searchParams} />;
}
