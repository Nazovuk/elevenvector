# M13.96 Durable Owner Identity

## Decision

ElevenVector uses one authenticated owner, not public registration or a general
multi-user account system. GitHub OAuth proves the external identity. The
application maps the GitHub numeric account subject to an immutable UUID in
`product_owners`; future personal rows reference that UUID.

The alternatives were rejected as follows:

- general multi-user auth adds signup, account lifecycle and roles that the
  single-primary-user product does not need;
- deployment protection cannot leave public football reads open while exposing
  a stable application identity to owner-only mutations;
- custom passwords or unsigned/browser identities increase secret and recovery
  risk without adding product value;
- Neon Auth is currently disabled and enabling it would introduce a separate
  production service change.

GitHub OAuth and Auth.js use existing zero-cost infrastructure. There is no
paid feature or incremental monetary cost. GitHub account recovery remains the
credential-recovery path.

## Identity and session contract

- External identity: `github` plus GitHub's immutable numeric account ID.
- Application identity: a randomly generated UUID inserted once into
  `product_owners` by a separately authorised production bootstrap.
- No public signup exists. An OAuth identity without an active exact database
  mapping is rejected.
- Auth.js issues an encrypted JWT session lasting 12 hours. Its standard cookie
  is HttpOnly, SameSite=Lax and Secure on HTTPS production origins.
- Auth.js owns OAuth state and mutation CSRF handling. Application code must not
  bypass its CSRF checks.
- `requireOwner()` is the canonical future mutation boundary. It resolves the
  session and rechecks the active owner row; missing database/auth-provider
  availability fails closed while public reads remain independent.
- Logout uses the Auth.js sign-out flow. Rotating `AUTH_SECRET` invalidates all
  sessions when emergency revocation is required.

Service authentication (`CRON_SECRET`, QStash signatures and scheduler trigger
provenance) is a separate trust domain and is never accepted as user identity.

## Bootstrap and recovery

Production activation must create one GitHub OAuth app, store its client ID,
client secret and a random `AUTH_SECRET` as encrypted Vercel environment values,
apply migration 0028, and insert exactly one owner row with an independently
generated UUID and the Founder's confirmed GitHub numeric account ID. Arbitrary
first-visitor bootstrap is forbidden.

If GitHub access changes, recover the GitHub account first. If account transfer
is unavoidable, a separately authorised transaction updates only
`auth_subject` on the existing owner UUID, preserving future personal-state
foreign keys, followed by `AUTH_SECRET` rotation.

## Future watchlist contract

M13.95 may create `personal_watchlist.owner_id UUID NOT NULL REFERENCES
product_owners(id) ON DELETE RESTRICT` and uniqueness on `(owner_id,
fixture_id)`. The owner row cannot be deleted while personal state exists.
Watchlist reads and writes must call `requireOwner()` and bind the returned UUID;
the client may never submit or select an owner ID.
