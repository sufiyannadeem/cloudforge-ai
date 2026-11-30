import { createHash } from "node:crypto";
import { isIP } from "node:net";

/** Opt-in only: ingress must overwrite/append the exact trusted hop chain and
 * prevent direct frontend access. Without that contract, use one shared bucket. */
export function loginBucket(headers: Headers): number {
  const configured = process.env.CLOUDFORGE_TRUSTED_PROXY_HOPS;
  if (!configured) return 1;
  if (!/^[1-4]$/.test(configured)) throw new Error("Invalid trusted proxy configuration");
  const value = headers.get("x-forwarded-for") ?? "";
  if (value.length > 256) throw new Error("Invalid proxy identity");
  const chain = value.split(",").map(value => value.trim());
  if (chain.length !== Number(configured) || chain.some(value => !isIP(value))) throw new Error("Invalid proxy identity");
  const address = chain[0];
  const canonical = isIP(address) === 6 ? new URL(`http://[${address}]`).hostname : address;
  // Fixed cardinality; hash collisions conservatively share an admission limit.
  return 1 + createHash("sha256").update(canonical).digest().readUInt32BE(0) % 4096;
}
