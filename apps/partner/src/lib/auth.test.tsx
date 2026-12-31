import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

let tell: (user: { uid: string } | null) => void = () => undefined;
const signedOut = vi.fn();
const firebase = { currentUser: null as { uid: string; getIdToken: (fresh?: boolean) => Promise<string> } | null };
vi.mock("firebase/auth", () => ({
  onIdTokenChanged: (_auth: unknown, listener: typeof tell) => { tell = listener; return () => undefined; },
  GoogleAuthProvider: class {}, createUserWithEmailAndPassword: vi.fn(), signInWithEmailAndPassword: vi.fn(),
  signInWithPopup: vi.fn(), signOut: (auth: unknown) => signedOut(auth), sendPasswordResetEmail: vi.fn(), updateProfile: vi.fn(),
}));
vi.mock("./firebase", () => ({ firebaseAuth: () => firebase }));

const { AuthProvider, authErrorMessage, useAuth } = await import("./auth");

afterEach(() => {
  cleanup();
  firebase.currentUser = null;
  vi.clearAllMocks();
});

describe("what one account loaded never shows to the next", () => {
  it("clears everything kept in memory when another account signs in or the account signs out", () => {
    const qc = new QueryClient();
    render(<QueryClientProvider client={qc}><AuthProvider><p>page</p></AuthProvider></QueryClientProvider>);
    const kept = () => qc.getQueryData(["addresses"]);

    act(() => tell({ uid: "ada" })); // the first answer from Firebase
    qc.setQueryData(["addresses"], ["Ada's home"]);
    act(() => tell({ uid: "ada" })); // a refreshed token for the same account
    expect(kept()).toEqual(["Ada's home"]);

    act(() => tell(null)); // signed out
    expect(kept()).toBeUndefined();

    qc.setQueryData(["addresses"], ["seen while signed out"]);
    act(() => tell({ uid: "bayo" })); // someone else signs in
    expect(kept()).toBeUndefined();
  });
});

describe("why somebody can't sign in", () => {
  const say = (code: string, google = false) => authErrorMessage({ code: `auth/${code}` }, google);

  it.each([
    ["too-many-requests", "Too many tries. Wait a few minutes, then try again."],
    ["user-disabled", "This account is switched off. Contact customer care."],
    ["popup-blocked", "Your browser blocked the sign-in window. Allow pop-ups and try again."],
    ["cancelled-popup-request", "Sign-in was cancelled."],
  ])("%s has its own words, not only \"please try again\"", (code, words) => expect(say(code, true)).toBe(words));

  it("speaks of a wrong password only to somebody who typed one", () => {
    expect(say("invalid-credential")).toBe("That email and password don't match.");
    expect(say("invalid-credential", true)).toBe("We couldn't sign you in. Please try again.");
  });
});

describe("a sign-in that the server refused", () => {
  let auth: ReturnType<typeof useAuth>;
  function Probe() {
    auth = useAuth();
    return null;
  }
  /** Somebody is signed in, and Firebase answers this when it is asked for a token. */
  function be(uid: string, answer: (fresh?: boolean) => Promise<string>) {
    const getIdToken = vi.fn(answer);
    firebase.currentUser = { uid, getIdToken };
    render(<QueryClientProvider client={new QueryClient()}><AuthProvider><Probe /></AuthProvider></QueryClientProvider>);
    return getIdToken;
  }
  const failed = (code: string) => Object.assign(new Error(`Firebase: Error (auth/${code}).`), { code: `auth/${code}` });

  it("is renewed once for all the requests that were refused together, and not again within a minute", async () => {
    vi.useFakeTimers();
    try {
      let n = 0;
      const token = be("ada", async (fresh) => (fresh ? `new-${++n}` : `new-${n}`));
      expect(await Promise.all([auth.renewToken(), auth.renewToken(), auth.renewToken()])).toEqual(["new-1", "new-1", "new-1"]);
      expect(token.mock.calls).toEqual([[true]]);
      expect(await auth.renewToken()).toBe("new-1"); // refused again: a newer one would not help
      expect(token).toHaveBeenLastCalledWith(false);
      vi.setSystemTime(Date.now() + 61_000);
      expect(await auth.renewToken()).toBe("new-2");
      cleanup();
      be("bayo", async (fresh) => (fresh ? "bayo-new" : "bayo-old")); // somebody else has a renewal of their own
      expect(await auth.renewToken()).toBe("bayo-new");
    } finally {
      vi.useRealTimers();
    }
  });

  it("is over when Firebase says so: they are signed out, which leads to the sign-in page", async () => {
    be("chidi", async () => { throw failed("user-token-expired"); });
    expect(await auth.renewToken()).toBeNull();
    expect(signedOut).toHaveBeenCalledTimes(1);
    expect(await auth.getToken()).toBeNull(); // the request goes out without one, instead of Firebase's own words
  });

  it("is not over because the connection is gone: nobody is signed out", async () => {
    be("dayo", async () => { throw failed("network-request-failed"); });
    await expect(auth.renewToken()).rejects.toMatchObject({ code: "auth/network-request-failed" });
    await expect(auth.getToken()).rejects.toMatchObject({ code: "auth/network-request-failed" });
    expect(signedOut).not.toHaveBeenCalled();
  });
});
