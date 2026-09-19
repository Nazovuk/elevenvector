import "server-only";

import { OwnerAuthorizationError, requireOwner } from "@/auth";
import { getWatchlist, getWatchlistFixtureState } from "@/lib/db";

export const UUID_PATTERN = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

export function canonicalFixtureId(value: FormDataEntryValue | string | null): string {
  if (typeof value !== "string" || !UUID_PATTERN.test(value)) {
    throw new Error("INVALID_FIXTURE_ID");
  }
  return value.toLowerCase();
}

export async function getOptionalWatchlistFixtureState(fixtureId: string) {
  try {
    const owner = await requireOwner();
    const state = await getWatchlistFixtureState(owner.id, fixtureId);
    return state.databaseState === "CONNECTED" ? state : null;
  } catch (error) {
    if (error instanceof OwnerAuthorizationError) return null;
    throw error;
  }
}

export async function getOwnerWatchlist() {
  const owner = await requireOwner();
  return getWatchlist(owner.id);
}
