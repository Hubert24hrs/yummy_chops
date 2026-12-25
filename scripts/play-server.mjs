// The servers a Google Play app can be built for (scripts/build-play-bundle.mjs).
//
// The build names its server every time. An app of the test server shows customers invented shops and takes no real
// payments, so it must never reach them because nobody said which server was meant.
export const SERVERS = {
  // Play's internal testing track only: invented demo shops, Paystack test mode.
  test: { id: "test", envFile: ".env.online", suffix: "-TEST-SERVER" },
  // Customers. The same settings as .env.online, with the production project's values (docs/DEPLOYMENT.md §6).
  production: { id: "production", envFile: ".env.production-apps", suffix: "" },
};

/** The server named by `--server test|production`. */
export function wantedServer(args) {
  const at = args.indexOf("--server");
  const server = at >= 0 ? SERVERS[args[at + 1]] : undefined;
  if (!server) {
    throw new Error("Say which server the app is for: --server test (Play's internal testing) or --server production (customers).");
  }
  return server;
}

/** Why an app of this server must not be built, from the server's `/v1/config/public` (null: it did not answer). */
export function serverProblem(server, config) {
  if (server.id === "test") return null;
  if (!config) return "the production server did not answer, so nothing shows that it is ready for customers";
  if (config.demo_shops === undefined) return "the server does not say whether its shops are real: deploy the current API first";
  if (config.demo_shops) return "the server is filled with the invented demo shops, so it is a test server";
  const providers = config.payment_providers ?? [];
  if (providers.includes("local_sandbox")) return "the server takes pretend payments, so it is a test server";
  if (!providers.length) return "the server has no payment provider, so customers could not pay by card";
  return null;
}
