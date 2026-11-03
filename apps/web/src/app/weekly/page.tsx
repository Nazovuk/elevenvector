import type { Metadata } from "next";
import { WeeklyIntelligenceBoard } from "@/components/weekly-board";
import { getChampionStatus, getWeeklyBoard } from "@/lib/db";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Weekly intelligence" };
export default async function WeeklyPage() {
  const [result, champion] = await Promise.all([getWeeklyBoard(), getChampionStatus()]);
  return <WeeklyIntelligenceBoard result={result} champion={champion} />;
}
