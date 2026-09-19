import NextAuth from "next-auth";

import { ownerAuthOptions } from "@/auth";

const handler = NextAuth(ownerAuthOptions);

export { handler as GET, handler as POST };
