import assert from "node:assert/strict";
import test from "node:test";

import { externalOwnerIdentity, resolveAuthorizedOwner, sessionOwnerId, validGitHubSubject } from "./owner-auth-policy.ts";

test("only a numeric GitHub subject is accepted", () => {
  assert.deepEqual(externalOwnerIdentity("github", "123456"), { provider: "github", subject: "123456" });
  assert.equal(externalOwnerIdentity("github", "owner"), null);
  assert.equal(externalOwnerIdentity("google", "123456"), null);
  assert.equal(validGitHubSubject("0"), false);
});

test("session owner identity is an immutable UUID", () => {
  const ownerId = "4e967c7e-4145-4f9c-8e2f-0ba38c55cc65";
  assert.equal(sessionOwnerId(ownerId), ownerId);
  assert.equal(sessionOwnerId("owner"), null);
  assert.equal(sessionOwnerId("4e967c7e-4145-4f9c-0e2f-0ba38c55cc65"), null);
});

test("only the exact mapped external identity resolves an owner", async () => {
  const owner = { id: "4e967c7e-4145-4f9c-8e2f-0ba38c55cc65" };
  const resolve = async (_provider: "github", subject: string) => subject === "123456" ? owner : null;
  assert.equal(await resolveAuthorizedOwner("github", "123456", resolve), owner);
  assert.equal(await resolveAuthorizedOwner("github", "999999", resolve), null);
  assert.equal(await resolveAuthorizedOwner("google", "123456", resolve), null);
});
