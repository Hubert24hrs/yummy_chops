#!/usr/bin/env node
// Builds the Google Play app bundles (.aab), signed with each app's upload key. Every build names its server:
//   --server test        the online test server (.env.online: invented shops, Paystack test mode), for Play's internal
//                        testing only. The files say TEST-SERVER in their name.
//   --server production  customers (.env.production-apps, the same settings with the production project's values). It
//                        refuses a server that still has the demo shops or that does not answer (play-server.mjs).
//
// The upload keys live OUTSIDE the repository, in C:/Users/HP/yummy-chops-play-keys (or PLAY_KEYS_DIR):
// <app>-upload.jks and <app>-key.properties (storeFile, storePassword, keyAlias, keyPassword). Never commit them.
// Google re-signs the apps with its own app-signing key (Play App Signing), so a lost upload key can be reset in
// Play Console; still, keep a backup of that folder.
//
//   node scripts/build-play-bundle.mjs --server production --build-number 2      # both; every upload needs a higher number
//   node scripts/build-play-bundle.mjs customer --server test --build-number 2
//
// Output: mobile/dist/play (git-ignored): yummy-chops-<version>-<number>.aab and yummy-chops-rider-<version>-<number>.aab.
import { spawnSync } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, readFileSync, rmSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { serverProblem, wantedServer } from "./play-server.mjs";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const isWin = process.platform === "win32";
const args = process.argv.slice(2);
const at = args.indexOf("--build-number");
const buildNumber = at >= 0 ? args[at + 1] : null;
if (!buildNumber || !/^\d+$/.test(buildNumber)) {
  console.error("Give --build-number N (a whole number higher than the last one uploaded to Play).");
  process.exit(1);
}
const keysDir = process.env.PLAY_KEYS_DIR || "C:/Users/HP/yummy-chops-play-keys";

let server;
try {
  server = wantedServer(args);
} catch (err) {
  console.error(err.message);
  process.exit(1);
}
const envFile = join(root, server.envFile);
if (!existsSync(envFile)) {
  console.error(`Missing ${server.envFile}: the ${server.id} server is not set up yet (docs/DEPLOYMENT.md §${server.id === "test" ? 8 : 6}).`);
  process.exit(1);
}
const env = Object.fromEntries(
  readFileSync(envFile, "utf8").split(/\r?\n/).filter((l) => l && !l.startsWith("#") && l.includes("="))
    .map((l) => [l.slice(0, l.indexOf("=")).trim(), l.slice(l.indexOf("=") + 1).trim()]),
);

const config = await fetch(`${env.API_URL}/v1/config/public`, { signal: AbortSignal.timeout(60_000) })
  .then((res) => (res.ok ? res.json() : null)).catch(() => null);
const problem = serverProblem(server, config);
if (problem) {
  console.error(`Not built: ${problem} (${env.API_URL}).`);
  process.exit(1);
}

const APPS = [
  { id: "customer", name: "yummy-chops", appId: env.CUSTOMER_FIREBASE_APP_ID },
  { id: "rider", name: "yummy-chops-rider", appId: env.RIDER_FIREBASE_APP_ID },
];
const wanted = APPS.filter((a) => args.includes(a.id));
const dist = join(root, "mobile/dist/play");
mkdirSync(dist, { recursive: true });

for (const app of wanted.length ? wanted : APPS) {
  const keyProps = join(keysDir, `${app.id}-key.properties`);
  if (!existsSync(keyProps)) { console.error(`No upload key for ${app.id}: ${keyProps}`); process.exit(1); }
  const version = readFileSync(join(root, "mobile", app.id, "pubspec.yaml"), "utf8").match(/^version:\s*([\d.]+)/m)[1];
  console.log(`\n==> Building ${app.name} ${version} (${buildNumber}) for ${env.API_URL}`);
  const res = spawnSync(isWin ? "flutter.bat" : "flutter", [
    "build", "appbundle", "--release", `--build-number=${buildNumber}`,
    `--dart-define=API_URL=${env.API_URL}`,
    `--dart-define=AGENTS_URL=${env.AGENTS_URL}`,
    "--dart-define=USE_FIREBASE_EMULATORS=false",
    // The app proves with Play Integrity that it is ours (Firebase App Check): the production servers ask for it.
    "--dart-define=APP_CHECK=play",
    `--dart-define=FIREBASE_API_KEY=${env.FIREBASE_API_KEY}`,
    `--dart-define=FIREBASE_APP_ID=${app.appId}`,
    `--dart-define=FIREBASE_PROJECT_ID=${env.FIREBASE_PROJECT_ID}`,
    `--dart-define=FIREBASE_SENDER_ID=${env.FIREBASE_SENDER_ID}`,
    ...(env.GOOGLE_WEB_CLIENT_ID ? [`--dart-define=GOOGLE_WEB_CLIENT_ID=${env.GOOGLE_WEB_CLIENT_ID}`] : []),
    ...(env.MAPS_ANDROID_KEY ? ["--dart-define=MAPS_ENABLED=true"] : []),
  ], {
    cwd: join(root, "mobile", app.id), stdio: "inherit", shell: isWin,
    env: {
      ...process.env,
      UPLOAD_KEY_PROPERTIES: keyProps,
      ...(env.MAPS_ANDROID_KEY ? { MAPS_API_KEY: env.MAPS_ANDROID_KEY } : {}),
    },
  });
  if (res.status !== 0) process.exit(res.status ?? 1);
  const out = join(dist, `${app.name}-${version}-${buildNumber}${server.suffix}.aab`);
  copyFileSync(join(root, "mobile", app.id, "build/app/outputs/bundle/release/app-release.aab"), out);
  rmSync(join(root, "mobile", app.id, "build/app"), { recursive: true, force: true });
  console.log(`Saved ${out}`);
}
