import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, render, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

interface FakeUser { uid: string; isAnonymous?: boolean; emailVerified?: boolean; getIdToken: (force?: boolean) => Promise<string> }
const fakeUser = (uid: string, isAnonymous = false): FakeUser => ({ uid, isAnonymous, getIdToken: vi.fn(async () => "token") });

let tell: (user: FakeUser | null) => void = () => undefined;
const fakeAuth = { currentUser: null as FakeUser | null };
const fb = vi.hoisted(() => ({
  signInAnonymously: vi.fn(),
  linkWithPopup: vi.fn(),
  linkWithCredential: vi.fn(),
  signInWithCredential: vi.fn(),
  signInWithPopup: vi.fn(),
  createUserWithEmailAndPassword: vi.fn(),
  updateProfile: vi.fn(),
  credentialFromError: vi.fn(),
  phoneCredentialFromError: vi.fn(),
  sendEmailVerification: vi.fn(),
  reload: vi.fn(),
  signOut: vi.fn(),
  linkWithPhoneNumber: vi.fn(),
  signInWithPhoneNumber: vi.fn(),
  clearCheck: vi.fn(),
}));
vi.mock("firebase/auth", () => ({
  onIdTokenChanged: (_auth: unknown, listener: typeof tell) => { tell = listener; return () => undefined; },
  GoogleAuthProvider: class { static credentialFromError = fb.credentialFromError; },
  OAuthProvider: class { constructor(public id: string) {} static credentialFromError = fb.credentialFromError; },
  EmailAuthProvider: { credential: (email: string, password: string) => ({ email, password }) },
  PhoneAuthProvider: { credentialFromError: fb.phoneCredentialFromError },
  RecaptchaVerifier: class { constructor(_auth: unknown, public box: HTMLElement) {} clear = () => fb.clearCheck(this.box); },
  createUserWithEmailAndPassword: fb.createUserWithEmailAndPassword, signInWithEmailAndPassword: vi.fn(),
  signInWithPopup: fb.signInWithPopup, signOut: fb.signOut, sendPasswordResetEmail: vi.fn(), updateProfile: fb.updateProfile,
  signInAnonymously: fb.signInAnonymously, linkWithPopup: fb.linkWithPopup, linkWithCredential: fb.linkWithCredential,
  signInWithCredential: fb.signInWithCredential, linkWithPhoneNumber: fb.linkWithPhoneNumber, signInWithPhoneNumber: fb.signInWithPhoneNumber,
  sendEmailVerification: fb.sendEmailVerification, reload: fb.reload,
}));
vi.mock("./firebase", () => ({ firebaseAuth: () => fakeAuth }));

const { AuthProvider, addWayMessage, authErrorMessage, useAuth } = await import("./auth");
const { rememberedPhone, rememberPhone } = await import("./contact-phone");

let auth: ReturnType<typeof useAuth>;
function Probe() {
  auth = useAuth();
  return <p>{auth.isGuest ? "guest" : auth.user ? "saved" : auth.sessionEnded ? "ended" : "nobody"}</p>;
}
function show(qc = new QueryClient()) {
  return render(<QueryClientProvider client={qc}><AuthProvider><Probe /></AuthProvider></QueryClientProvider>);
}

beforeEach(() => {
  fb.sendEmailVerification.mockResolvedValue(undefined);
});
afterEach(() => {
  cleanup();
  fakeAuth.currentUser = null;
  window.localStorage.clear();
  Object.values(fb).forEach((f) => f.mockReset());
});

const failed = (code: string) => Object.assign(new Error(`Firebase: Error (auth/${code}).`), { code: `auth/${code}` });
/** Somebody is signed in, as Firebase says it. */
function be(user: FakeUser | null) {
  fakeAuth.currentUser = user;
  act(() => tell(user));
}

describe("what one account loaded never shows to the next", () => {
  it("clears everything kept in memory when another account signs in or the account signs out", () => {
    fb.signInAnonymously.mockReturnValue(new Promise(() => undefined));
    const qc = new QueryClient();
    show(qc);
    const kept = () => qc.getQueryData(["addresses"]);

    act(() => tell(fakeUser("ada"))); // the first answer from Firebase
    qc.setQueryData(["addresses"], ["Ada's home"]);
    act(() => tell(fakeUser("ada"))); // a refreshed token for the same account
    expect(kept()).toEqual(["Ada's home"]);

    act(() => tell(null)); // signed out
    expect(kept()).toBeUndefined();

    qc.setQueryData(["addresses"], ["seen while signed out"]);
    act(() => tell(fakeUser("bayo"))); // someone else signs in
    expect(kept()).toBeUndefined();
  });
});

describe("guest mode (ADR-0032)", () => {
  it("signs in a guest by itself when nobody is signed in, and asks where to deliver once", async () => {
    fb.signInAnonymously.mockImplementation(async () => {
      fakeAuth.currentUser = fakeUser("guest-1", true);
      tell(fakeAuth.currentUser);
    });
    const view = show();
    act(() => tell(null));
    await waitFor(() => expect(view.getByText("guest")).toBeTruthy());
    expect(fb.signInAnonymously).toHaveBeenCalledTimes(1);
    expect(auth.askWhereToDeliver).toBe(true);
    act(() => auth.askedWhereToDeliver());
    expect(auth.askWhereToDeliver).toBe(false);
  });

  it("reports a failed guest sign-in, and Try again signs in", async () => {
    fb.signInAnonymously.mockRejectedValueOnce(Object.assign(new Error("offline"), { code: "auth/network-request-failed" }));
    show();
    act(() => tell(null));
    await waitFor(() => expect(auth.guestError).toBeTruthy());

    fb.signInAnonymously.mockImplementation(async () => {
      fakeAuth.currentUser = fakeUser("guest-2", true);
      tell(fakeAuth.currentUser);
    });
    await act(() => auth.retryGuest());
    expect(auth.guestError).toBeNull();
    expect(auth.isGuest).toBe(true);
  });

  it("Continue with Google links Google to the guest, so the account keeps its orders", async () => {
    const guest = fakeUser("guest-1", true);
    fakeAuth.currentUser = guest;
    fb.linkWithPopup.mockImplementation(async () => { guest.isAnonymous = false; });
    const view = show();
    act(() => tell(guest));
    let result: string | undefined;
    await act(async () => { result = await auth.signInWithGoogle(); });
    expect(fb.linkWithPopup).toHaveBeenCalledWith(guest, expect.anything());
    expect(fb.signInWithPopup).not.toHaveBeenCalled();
    expect(result).toBe("linked");
    expect(view.getByText("saved")).toBeTruthy();
    act(() => tell(guest)); // Firebase tells of the new token
    expect(auth.leftGuest).toBe(false); // they kept everything
  });

  it("signs in to the Google account instead when it already exists", async () => {
    const guest = fakeUser("guest-1", true);
    fakeAuth.currentUser = guest;
    const error = Object.assign(new Error("in use"), { code: "auth/credential-already-in-use" });
    fb.linkWithPopup.mockRejectedValue(error);
    fb.credentialFromError.mockReturnValue({ providerId: "google.com" });
    show();
    act(() => tell(guest));
    let result: string | undefined;
    await act(async () => { result = await auth.signInWithGoogle(); });
    expect(fb.credentialFromError).toHaveBeenCalledWith(error);
    expect(fb.signInWithCredential).toHaveBeenCalledWith(fakeAuth, { providerId: "google.com" });
    expect(result).toBe("switched");
  });

  it("says that the guest's orders stay behind when somebody signs in to an account that was there, until it is closed", () => {
    show();
    be(fakeUser("ada")); // back on their own device
    expect(auth.leftGuest).toBe(false);
    be(fakeUser("guest-1", true));
    expect(auth.leftGuest).toBe(false);
    be(fakeUser("ada"));
    expect(auth.leftGuest).toBe(true);
    be(fakeUser("ada")); // only a new token
    expect(auth.leftGuest).toBe(true);
    act(() => auth.closeLeftGuest());
    expect(auth.leftGuest).toBe(false);
  });

  it("Continue with Apple links the Apple provider the same way", async () => {
    const guest = fakeUser("guest-1", true);
    fakeAuth.currentUser = guest;
    show();
    act(() => tell(guest));
    await act(async () => { await auth.signInWithApple(); });
    expect(fb.linkWithPopup).toHaveBeenCalledWith(guest, expect.objectContaining({ id: "apple.com" }));
  });

  it("an email sign-up from a guest links the email instead of making a new account", async () => {
    const guest = fakeUser("guest-1", true);
    fakeAuth.currentUser = guest;
    fb.linkWithCredential.mockResolvedValue({ user: guest });
    show();
    act(() => tell(guest));
    await act(() => auth.signUp("Ada", "ada@example.com", "secret1"));
    expect(fb.linkWithCredential).toHaveBeenCalledWith(guest, { email: "ada@example.com", password: "secret1" });
    expect(fb.createUserWithEmailAndPassword).not.toHaveBeenCalled();
    expect(fb.updateProfile).toHaveBeenCalledWith(guest, { displayName: "Ada" });
  });
});

describe("a sign-in that has ended", () => {
  const tokens = (answer: (force?: boolean) => Promise<string>) => ({ ...fakeUser("ada"), getIdToken: vi.fn(answer) });

  it("of a saved account is said, and nobody becomes a new guest without a word", async () => {
    const ada = tokens(async () => { throw failed("user-token-expired"); });
    fb.signOut.mockImplementation(async () => be(null));
    const view = show();
    be(ada);
    expect(view.getByText("saved")).toBeTruthy();
    let token: string | null = "?";
    await act(async () => { token = await auth.getToken(); });
    expect(token).toBeNull(); // the request goes out without one, instead of Firebase's own words
    expect(fb.signOut).toHaveBeenCalledTimes(1);
    expect(view.getByText("ended")).toBeTruthy();
    expect(fb.signInAnonymously).not.toHaveBeenCalled();

    // They can go on without their account.
    fb.signInAnonymously.mockImplementation(async () => be(fakeUser("guest-1", true)));
    await act(() => auth.continueAsGuest());
    expect(view.getByText("guest")).toBeTruthy();
    expect(auth.sessionEnded).toBe(false);
  });

  it("is noticed at the next visit too, and signing in again ends it", () => {
    const first = show();
    be(fakeUser("ada"));
    first.unmount();
    const view = show();
    be(null); // Firebase looked: the account is switched off, or has a new password
    expect(view.getByText("ended")).toBeTruthy();
    expect(fb.signInAnonymously).not.toHaveBeenCalled();
    be(fakeUser("ada"));
    expect(view.getByText("saved")).toBeTruthy();
    expect(auth.sessionEnded).toBe(false);
  });

  it("is not what signing out is, nor the end of a guest", async () => {
    fb.signInAnonymously.mockResolvedValue(undefined);
    fb.signOut.mockImplementation(async () => be(null));
    show();
    be(fakeUser("ada"));
    await act(() => auth.signOut());
    expect(auth.sessionEnded).toBe(false);
    expect(fb.signInAnonymously).toHaveBeenCalledTimes(1);
    be(fakeUser("guest-1", true));
    be(null);
    expect(auth.sessionEnded).toBe(false);
    expect(fb.signInAnonymously).toHaveBeenCalledTimes(2);
  });

  it("the number for the rider leaves with the account, and stays with a guest", async () => {
    fb.signInAnonymously.mockResolvedValue(undefined);
    fb.signOut.mockImplementation(async () => be(null));
    show();
    be(fakeUser("guest-1", true));
    rememberPhone("+2348030000001", "guest-1");
    be(fakeUser("guest-1", true)); // the same guest, at the next visit
    expect(rememberedPhone("guest-1")).toBe("+2348030000001");
    be(fakeUser("guest-1")); // who saves the account
    expect(rememberedPhone("guest-1")).toBe("+2348030000001");
    await act(() => auth.signOut()); // "Delete my account" ends with it, too
    expect(rememberedPhone("guest-1")).toBeNull();

    be(fakeUser("ada"));
    rememberPhone("+2348030000001", "ada");
    be(null); // ended somewhere else
    expect(auth.sessionEnded).toBe(true);
    expect(rememberedPhone("ada")).toBe("+2348030000001"); // they may sign in again
    be(fakeUser("bob")); // or somebody else does: the rider must not call Ada about Bob's order
    expect(rememberedPhone("bob")).toBeNull();
    be(null);
    await act(() => auth.continueAsGuest());
    expect(rememberedPhone("ada")).toBeNull();
  });

  it("a number that was kept before it had an owner is still filled in", () => {
    window.localStorage.setItem("gudmeal.contact-phone.v1", "+2348030000002");
    expect(rememberedPhone("ada")).toBe("+2348030000002");
    rememberPhone("+2348030000003", undefined);
    expect(rememberedPhone("bob")).toBe("+2348030000003");
  });

  it("is not a lost connection: nobody is signed out", async () => {
    const view = show();
    be(tokens(async () => { throw failed("network-request-failed"); }));
    await expect(auth.getToken()).rejects.toMatchObject({ code: "auth/network-request-failed" });
    await expect(auth.renewToken()).rejects.toMatchObject({ code: "auth/network-request-failed" });
    expect(fb.signOut).not.toHaveBeenCalled();
    expect(view.getByText("saved")).toBeTruthy();
  });

  it("is renewed once for all the requests that were refused together, and not again within a minute", async () => {
    vi.useFakeTimers();
    try {
      let n = 0;
      const ada = { ...tokens(async (force) => (force ? `new-${++n}` : `new-${n}`)), uid: "ada-2" };
      show();
      be(ada);
      expect(await Promise.all([auth.renewToken(), auth.renewToken(), auth.renewToken()])).toEqual(["new-1", "new-1", "new-1"]);
      expect(ada.getIdToken.mock.calls).toEqual([[true]]);
      expect(await auth.renewToken()).toBe("new-1"); // refused again: a newer one would not help
      expect(ada.getIdToken).toHaveBeenLastCalledWith(false);
      vi.setSystemTime(Date.now() + 61_000);
      expect(await auth.renewToken()).toBe("new-2");
      // Somebody else has a renewal of their own.
      const bayo = { ...tokens(async (force) => (force ? "bayo-new" : "bayo-old")), uid: "bayo" };
      be(bayo);
      expect(await auth.renewToken()).toBe("bayo-new");
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("a phone number", () => {
  const holder = () => document.body.appendChild(document.createElement("div"));
  const go = () => new AbortController().signal;

  it("is added to the guest, who keeps their orders", async () => {
    const guest = fakeUser("guest-1", true);
    const confirm = vi.fn(async () => { guest.isAnonymous = false; });
    fb.linkWithPhoneNumber.mockResolvedValue({ confirm });
    const view = show();
    be(guest);
    const place = holder();
    const signIn = await auth.sendPhoneCode("+2348030000000", place, go(), false);
    expect(fb.linkWithPhoneNumber).toHaveBeenCalledWith(guest, "+2348030000000", expect.anything());
    expect(fb.clearCheck).toHaveBeenCalledTimes(1);
    expect(place.children).toHaveLength(0); // nothing is left for the next one to stumble over
    let result: string | undefined;
    await act(async () => { result = await signIn("123456"); });
    expect(confirm).toHaveBeenCalledWith("123456");
    expect(result).toBe("linked");
    expect(view.getByText("saved")).toBeTruthy();
  });

  it("that has an account already signs in to that one; a wrong code can be typed again", async () => {
    const guest = fakeUser("guest-1", true);
    const taken = failed("account-exists-with-different-credential");
    const confirm = vi.fn().mockRejectedValueOnce(failed("invalid-verification-code")).mockRejectedValue(taken);
    fb.linkWithPhoneNumber.mockResolvedValue({ confirm });
    fb.phoneCredentialFromError.mockReturnValue({ providerId: "phone" });
    show();
    be(guest);
    const signIn = await auth.sendPhoneCode("+2348030000000", holder(), go(), false);
    await expect(signIn("000000")).rejects.toMatchObject({ code: "auth/invalid-verification-code" });
    expect(fb.signInWithCredential).not.toHaveBeenCalled();
    let result: string | undefined;
    await act(async () => { result = await signIn("123456"); });
    expect(fb.phoneCredentialFromError).toHaveBeenCalledWith(taken);
    expect(fb.signInWithCredential).toHaveBeenCalledWith(fakeAuth, { providerId: "phone" });
    expect(result).toBe("switched");
  });

  it("signs in when nobody is, and a puzzle that was closed can be given up", async () => {
    show();
    fb.signInWithPhoneNumber.mockResolvedValueOnce({ confirm: async () => undefined }).mockReturnValueOnce(new Promise(() => undefined));
    const signIn = await auth.sendPhoneCode("+2348030000000", holder(), go(), false);
    let result: string | undefined;
    await act(async () => { result = await signIn("123456"); });
    expect(result).toBe("signed-in");

    const stop = new AbortController();
    const waiting = auth.sendPhoneCode("+2348030000000", holder(), stop.signal, false);
    stop.abort();
    await expect(waiting).rejects.toMatchObject({ name: "AbortError" });
    expect(fb.clearCheck).toHaveBeenCalledTimes(2); // the next try gets a new check
  });
});

describe("another way to sign in to the same account", () => {
  it("Google and an email address are added, and the server hears of them", async () => {
    const ada = { ...fakeUser("ada"), emailVerified: false };
    const qc = new QueryClient();
    const again = vi.spyOn(qc, "invalidateQueries");
    show(qc);
    be(ada);
    await act(() => auth.addGoogle());
    expect(fb.linkWithPopup).toHaveBeenCalledWith(ada, expect.anything());
    expect(fb.signInWithPopup).not.toHaveBeenCalled(); // that would leave the account
    expect(ada.getIdToken).toHaveBeenLastCalledWith(true);
    expect(again).toHaveBeenCalledWith({ queryKey: ["profile"] });

    fb.sendEmailVerification.mockRejectedValue(failed("too-many-requests")); // the address is added all the same
    await act(() => auth.addEmail("ada@example.com", "secret1"));
    expect(fb.linkWithCredential).toHaveBeenCalledWith(ada, { email: "ada@example.com", password: "secret1" });
    expect(fb.sendEmailVerification).toHaveBeenCalledWith(ada);
    expect(ada.getIdToken).toHaveBeenCalledTimes(2);
    ada.emailVerified = true; // the address of their Google account
    await act(() => auth.addEmail("ada@example.com", "secret1"));
    expect(fb.sendEmailVerification).toHaveBeenCalledTimes(1);
  });

  it("a number is added with its code; the number of another account is an error, and they stay in theirs", async () => {
    const ada = fakeUser("ada");
    const taken = failed("account-exists-with-different-credential");
    fb.linkWithPhoneNumber.mockResolvedValue({ confirm: vi.fn().mockRejectedValueOnce(taken).mockResolvedValue(undefined) });
    show();
    be(ada);
    const add = await auth.sendPhoneCode("+2348030000000", document.createElement("div"), new AbortController().signal, true);
    expect(fb.linkWithPhoneNumber).toHaveBeenCalledWith(ada, "+2348030000000", expect.anything());
    expect(fb.signInWithPhoneNumber).not.toHaveBeenCalled();
    await expect(add("123456")).rejects.toBe(taken);
    expect(fb.signInWithCredential).not.toHaveBeenCalled();
    let result: string | undefined;
    await act(async () => { result = await add("123456"); });
    expect(result).toBe("linked");
    expect(ada.getIdToken).toHaveBeenCalledWith(true);
  });

  it("says why it could not be added", () => {
    for (const code of ["credential-already-in-use", "email-already-in-use", "account-exists-with-different-credential"]) {
      expect(addWayMessage(failed(code), "phone")).toBe("This phone number already belongs to another Yummy Chops account. Use another number.");
    }
    expect(addWayMessage(failed("credential-already-in-use"), "google.com")).toMatch(/^This Google account already belongs to another/);
    expect(addWayMessage(failed("email-already-in-use"), "password")).toMatch(/^This email address already belongs to another/);
    expect(addWayMessage(failed("invalid-verification-code"), "phone")).toBe("That code isn't right. Check the text message and try again.");
    expect(addWayMessage(new Error("boom"), "phone")).toBe("We couldn't add it. Please try again.");
  });
});

describe("the e-mail address of an account", () => {
  it("gets a link to confirm it when the account is made; without it the account is there all the same", async () => {
    const guest = fakeUser("guest-1", true);
    fb.linkWithCredential.mockResolvedValue({ user: guest });
    fb.sendEmailVerification.mockRejectedValue(failed("too-many-requests"));
    show();
    be(guest);
    await act(() => auth.signUp("Ada", "ada@example.com", "secret1"));
    expect(fb.sendEmailVerification).toHaveBeenCalledWith(guest);
    await expect(auth.sendConfirmation()).rejects.toMatchObject({ code: "auth/too-many-requests" }); // asked for: then it is said
  });

  it("is looked at again, and the server hears of it", async () => {
    const ada = { ...fakeUser("ada"), emailVerified: false };
    show();
    be(ada);
    const { checkConfirmation } = auth;
    fb.reload.mockImplementation(async () => tell(ada)); // Firebase tells of it every time that somebody looks
    await act(() => auth.checkConfirmation());
    expect(ada.getIdToken).not.toHaveBeenCalled(); // not confirmed yet
    expect(auth.checkConfirmation).toBe(checkConfirmation); // a page that looks when this changes would never stop
    const before = auth;
    fb.reload.mockImplementation(async () => { ada.emailVerified = true; });
    await act(() => auth.checkConfirmation());
    expect(ada.getIdToken).toHaveBeenCalledWith(true);
    expect(auth).not.toBe(before); // the page looks again, although it is the same user
    fb.reload.mockClear();
    await act(() => auth.checkConfirmation());
    expect(fb.reload).not.toHaveBeenCalled(); // nothing to look for any more
  });
});

describe("the name", () => {
  it("is changed where the server reads it, also a guest's, and the page shows it at once", async () => {
    const guest = { ...fakeUser("guest-1", true), displayName: null as string | null };
    fb.updateProfile.mockImplementation(async (account: typeof guest, { displayName }: { displayName: string }) => { account.displayName = displayName; });
    show();
    be(guest);
    const before = auth;
    await act(() => auth.rename("Ada Obi"));
    expect(guest.getIdToken).toHaveBeenCalledWith(true);
    expect(auth).not.toBe(before); // the page looks again, although it is the same user
    expect(auth.user?.displayName).toBe("Ada Obi");
    expect(auth.isGuest).toBe(true); // still the guest that they were
    fb.updateProfile.mockRejectedValue(failed("network-request-failed"));
    await expect(auth.rename("Ada")).rejects.toMatchObject({ code: "auth/network-request-failed" });
  });
});

describe("what went wrong when signing in", () => {
  it("is said in words, for a password, a phone number and Google", () => {
    const say = (code: string, way?: "other") => authErrorMessage(failed(code), way);
    expect(say("invalid-credential")).toBe("That email and password don't match.");
    expect(say("invalid-credential", "other")).toBe("We couldn't sign you in. Please try again."); // there is no password
    expect(say("invalid-verification-code")).toBe("That code isn't right. Check the text message and try again.");
    expect(say("code-expired")).toBe("That code has expired. Ask for a new one.");
    expect(say("too-many-requests")).toBe("Too many tries. Wait a few minutes, then try again.");
    expect(say("invalid-phone-number")).toMatch(/^Enter a Nigerian phone number/);
    expect(say("network-request-failed")).toBe("We couldn't reach the sign-in service. Check your connection and try again.");
    expect(say("popup-closed-by-user", "other")).toBe("Sign-in was cancelled.");
    expect(say("operation-not-allowed", "other")).toBe("This way to sign in is not available right now. Try another one.");
    expect(say("something-new")).toBe("We couldn't sign you in. Please try again.");
    expect(authErrorMessage(null)).toBe("We couldn't sign you in. Please try again.");
    expect(authErrorMessage(failed("something-new"), "other", "We couldn't send it.")).toBe("We couldn't send it.");
  });
});
