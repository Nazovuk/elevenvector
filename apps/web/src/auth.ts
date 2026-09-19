import "server-only";

import type { NextAuthOptions } from "next-auth";
import { getServerSession } from "next-auth";
import GitHubProvider from "next-auth/providers/github";

import { getActiveOwnerByAuthIdentity, getActiveOwnerById, type ProductOwnerIdentity } from "@/lib/db";
import { resolveAuthorizedOwner, sessionOwnerId } from "@/lib/owner-auth-policy";

export const ownerAuthOptions: NextAuthOptions = {
  providers: [
    GitHubProvider({
      clientId: process.env.AUTH_GITHUB_ID ?? "not-configured",
      clientSecret: process.env.AUTH_GITHUB_SECRET ?? "not-configured",
    }),
  ],
  secret: process.env.AUTH_SECRET,
  session: { strategy: "jwt", maxAge: 12 * 60 * 60 },
  pages: { signIn: "/owner", error: "/owner" },
  callbacks: {
    async signIn({ account }) {
      return Boolean(await resolveAuthorizedOwner(
        account?.provider,
        account?.providerAccountId,
        getActiveOwnerByAuthIdentity,
      ));
    },
    async jwt({ token, account }) {
      if (account) {
        const owner = await resolveAuthorizedOwner(
          account.provider,
          account.providerAccountId,
          getActiveOwnerByAuthIdentity,
        );
        if (owner) token.ownerId = owner.id;
        else delete token.ownerId;
      }
      return token;
    },
    async session({ session, token }) {
      const ownerId = sessionOwnerId(token.ownerId);
      if (session.user && ownerId) session.user.ownerId = ownerId;
      return session;
    },
  },
};

export async function getOwner(): Promise<ProductOwnerIdentity | null> {
  const session = await getServerSession(ownerAuthOptions);
  const ownerId = sessionOwnerId(session?.user?.ownerId);
  return ownerId ? getActiveOwnerById(ownerId) : null;
}

export class OwnerAuthorizationError extends Error {
  constructor() {
    super("OWNER_AUTHENTICATION_REQUIRED");
    this.name = "OwnerAuthorizationError";
  }
}

export async function requireOwner(): Promise<ProductOwnerIdentity> {
  const owner = await getOwner();
  if (!owner) throw new OwnerAuthorizationError();
  return owner;
}
