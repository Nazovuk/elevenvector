"use server";

import { revalidatePath } from "next/cache";

import { requireOwner } from "@/auth";
import { removeWatchlistFixture, saveWatchlistFixture } from "@/lib/db";
import { canonicalFixtureId } from "@/lib/watchlist";

export async function saveFixtureForReview(formData: FormData): Promise<void> {
  const owner = await requireOwner();
  const fixtureId = canonicalFixtureId(formData.get("fixtureId"));
  const result = await saveWatchlistFixture(owner.id, fixtureId);
  if (!result.fixtureExists) throw new Error("FIXTURE_NOT_FOUND");
  revalidatePath("/watchlist");
  revalidatePath(`/matches/${fixtureId}`);
}

export async function removeFixtureFromWatchlist(formData: FormData): Promise<void> {
  const owner = await requireOwner();
  const fixtureId = canonicalFixtureId(formData.get("fixtureId"));
  const result = await removeWatchlistFixture(owner.id, fixtureId);
  if (!result.fixtureExists) throw new Error("FIXTURE_NOT_FOUND");
  revalidatePath("/watchlist");
  revalidatePath(`/matches/${fixtureId}`);
}
