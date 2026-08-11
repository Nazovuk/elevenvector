import versionManifest from "../../../packages/contracts/version-manifest.json";

/** The shared foundation version state; no application runtime is present in M0. */
export const foundationVersionManifest = versionManifest;

export type FoundationVersionManifest = typeof foundationVersionManifest;
