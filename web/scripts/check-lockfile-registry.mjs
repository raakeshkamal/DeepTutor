#!/usr/bin/env node

// Guard for LEAR-138: every resolved tarball URL in package-lock.json must
// point at registry.npmjs.org. A mirror URL fails plain `npm ci` on machines
// that cannot reach the mirror, so the lockfile check fails first.

import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const webRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const lockPath = process.argv[2]
  ? path.resolve(process.argv[2])
  : path.join(webRoot, "package-lock.json");

const lock = JSON.parse(readFileSync(lockPath, "utf8"));
const offenders = [];
let checked = 0;

for (const [entryPath, entry] of Object.entries(lock.packages ?? {})) {
  const resolved = entry?.resolved;
  if (typeof resolved !== "string") continue;
  checked += 1;
  let host = "";
  try {
    host = new URL(resolved).host;
  } catch {
    offenders.push(`${entryPath}: unparseable resolved URL ${resolved}`);
    continue;
  }
  if (host !== "registry.npmjs.org") {
    offenders.push(`${entryPath}: ${resolved}`);
  }
}

if (offenders.length > 0) {
  console.error(
    `lockfile registry check failed: ${offenders.length} of ${checked} resolved URLs are not on registry.npmjs.org`,
  );
  for (const offender of offenders.slice(0, 10)) {
    console.error(`  ${offender}`);
  }
  process.exit(1);
}

console.log(`lockfile registry check passed: ${checked} resolved URLs on registry.npmjs.org`);
