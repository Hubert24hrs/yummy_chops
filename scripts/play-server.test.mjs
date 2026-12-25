// Which server a Google Play app may talk to.   node --test scripts/play-server.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";
import { SERVERS, serverProblem, wantedServer } from "./play-server.mjs";

test("the server is always named: a store app never gets the test server by default", () => {
  assert.throws(() => wantedServer(["--build-number", "2"]), /--server test/);
  assert.throws(() => wantedServer(["--server", "staging"]), /--server test/);
  assert.equal(wantedServer(["customer", "--server", "production"]), SERVERS.production);
  assert.equal(wantedServer(["--server", "test"]), SERVERS.test);
});

test("files for testers say so in their name", () => {
  assert.equal(SERVERS.test.suffix, "-TEST-SERVER");
  assert.equal(SERVERS.production.suffix, "");
  assert.notEqual(SERVERS.test.envFile, SERVERS.production.envFile);
});

test("a production app refuses a server that is not ready for customers", () => {
  const ready = { demo_shops: false, payment_providers: ["paystack"] };
  assert.equal(serverProblem(SERVERS.production, ready), null);
  assert.match(serverProblem(SERVERS.production, { ...ready, demo_shops: true }), /invented demo shops/);
  assert.match(serverProblem(SERVERS.production, { ...ready, payment_providers: ["local_sandbox", "paystack"] }), /pretend payments/);
  assert.match(serverProblem(SERVERS.production, { ...ready, payment_providers: [] }), /no payment provider/);
  // An older server that does not say, and one that does not answer, are not known to be ready.
  assert.match(serverProblem(SERVERS.production, { payment_providers: ["paystack"] }), /does not say/);
  assert.match(serverProblem(SERVERS.production, null), /did not answer/);
});

test("a tester app may use the test server, demo shops and all", () => {
  assert.equal(serverProblem(SERVERS.test, { demo_shops: true, payment_providers: ["paystack"] }), null);
  assert.equal(serverProblem(SERVERS.test, null), null);
});
