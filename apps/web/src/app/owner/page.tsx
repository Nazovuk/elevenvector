import type { Metadata } from "next";

import { getOwner } from "@/auth";
import { OwnerSessionControl } from "@/components/owner-session-control";
import { PageHeader, Section } from "@/components/ui";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Owner access" };

export default async function OwnerPage() {
  const owner = await getOwner();
  return <>
    <PageHeader eyebrow="Personal state" title="Owner access" description="Authentication for private personal features. Football evidence remains publicly readable." />
    <Section title={owner ? "Owner session active" : "Owner sign-in required"}>
      <div className="panel-body owner-access-panel">
        <p>{owner ? "This browser is authorised for private personal state." : "Sign in with the approved GitHub account to access future private personal features."}</p>
        <OwnerSessionControl authenticated={Boolean(owner)} />
      </div>
    </Section>
  </>;
}
