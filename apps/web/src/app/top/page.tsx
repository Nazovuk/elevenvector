import { redirect } from "next/navigation";

export default async function TopCompatibilityPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const params = await searchParams;
  const query = new URLSearchParams();
  query.set("view", "opportunities");
  for (const key of ["date", "mode", "competition", "wh", "decision", "prediction", "market"] as const) {
    const value = params[key];
    const first = Array.isArray(value) ? value[0] : value;
    if (first) query.set(key, first);
  }
  redirect(`/?${query.toString()}`);
}
