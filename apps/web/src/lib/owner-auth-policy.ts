export const OWNER_AUTH_PROVIDER = "github" as const;

export function validGitHubSubject(value: unknown): value is string {
  return typeof value === "string" && /^[1-9][0-9]*$/.test(value);
}

export function validOwnerId(value: unknown): value is string {
  return typeof value === "string"
    && /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(value);
}

export function externalOwnerIdentity(provider: unknown, subject: unknown): { provider: typeof OWNER_AUTH_PROVIDER; subject: string } | null {
  if (provider !== OWNER_AUTH_PROVIDER || !validGitHubSubject(subject)) return null;
  return { provider: OWNER_AUTH_PROVIDER, subject };
}

export function sessionOwnerId(value: unknown): string | null {
  return validOwnerId(value) ? value : null;
}

export async function resolveAuthorizedOwner<T>(
  provider: unknown,
  subject: unknown,
  resolve: (provider: typeof OWNER_AUTH_PROVIDER, subject: string) => Promise<T | null>,
): Promise<T | null> {
  const identity = externalOwnerIdentity(provider, subject);
  return identity ? resolve(identity.provider, identity.subject) : null;
}
