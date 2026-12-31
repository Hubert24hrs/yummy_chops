"use client";

import {
  EmailAuthProvider,
  GoogleAuthProvider,
  OAuthProvider,
  PhoneAuthProvider,
  RecaptchaVerifier,
  createUserWithEmailAndPassword,
  linkWithCredential,
  linkWithPhoneNumber,
  linkWithPopup,
  onIdTokenChanged,
  reload,
  sendEmailVerification,
  sendPasswordResetEmail,
  signInAnonymously,
  signInWithCredential,
  signInWithEmailAndPassword,
  signInWithPhoneNumber,
  signInWithPopup,
  signOut,
  updateProfile,
  type AuthCredential,
  type AuthProvider as FirebaseAuthProvider,
  type User,
} from "firebase/auth";
import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { forgetPhone, INVALID_PHONE } from "./contact-phone";
import { firebaseAuth } from "./firebase";

/**
 * How saving the account with Google/Apple or a phone number went: "linked" kept the guest account (its orders and
 * addresses) and added the provider to it; "switched" means that an account with it already existed, so we signed in to it
 * instead (the cart stays in this browser; the guest's orders stay with the guest); "signed-in" is a plain sign-in.
 */
export type SaveResult = "linked" | "switched" | "signed-in";

/** Checks the code from the text message and signs in with it. */
export type ConfirmCode = (code: string) => Promise<SaveResult>;

interface AuthState {
  user: User | null;
  /** Firebase has not said yet who is signed in. */
  loading: boolean;
  /** The signed-in user is a guest (Firebase anonymous sign-in, ADR-0032). */
  isGuest: boolean;
  /** The quiet guest sign-in failed (no network, ...); `retryGuest` tries again. */
  guestError: unknown;
  retryGuest: () => Promise<void>;
  /**
   * The sign-in of a saved account has ended for good (a new password, an account that was switched off). Nobody is signed
   * in then, and nobody becomes a new guest without a word: they sign in again, or say that they go on as a guest.
   */
  sessionEnded: boolean;
  continueAsGuest: () => Promise<void>;
  /**
   * A guest has signed in to an account that was there already, in whichever way: the cart stays in this browser, but the
   * guest's orders stay with the guest. True until they have closed the note about it (`SwitchedNote`).
   */
  leftGuest: boolean;
  closeLeftGuest: () => void;
  /** True from the moment a fresh guest is signed in until they have been asked where to deliver. */
  askWhereToDeliver: boolean;
  askedWhereToDeliver: () => void;
  getToken: () => Promise<string | null>;
  /** After the server refused the token: a new one, or null when the sign-in has ended. */
  renewToken: () => Promise<string | null>;
  /** A fresh sign-in token now, e.g. after the account became a rider (the token carries the role). */
  refreshToken: () => Promise<void>;
  signIn: (email: string, password: string) => Promise<void>;
  /** Emails a link to choose a new password; quiet when the address has no account. */
  sendPasswordReset: (email: string) => Promise<void>;
  /** Creates an email account; from a guest it links the email to the guest so the account keeps its orders. */
  signUp: (name: string, email: string, password: string) => Promise<void>;
  /** "Send the e-mail again", for an address that is not confirmed yet. */
  sendConfirmation: () => Promise<void>;
  /** Whether the address was confirmed meanwhile: that happens on another page, or on the phone. */
  checkConfirmation: () => Promise<void>;
  signInWithGoogle: () => Promise<SaveResult>;
  signInWithApple: () => Promise<SaveResult>;
  /**
   * Sends a code by text message to a number in E.164. Google first checks that a person is asking (reCAPTCHA), inside
   * `holder`: an empty element of the page. A puzzle that was closed never answers, so `stop` ends the waiting. `adding`: the
   * number becomes another way to sign in to the account they are in, as with `addGoogle`.
   */
  sendPhoneCode: (phone: string, holder: HTMLElement, stop: AbortSignal, adding: boolean) => Promise<ConfirmCode>;
  /**
   * Adds another way to sign in to the account they are in: they stay who they are. What belongs to somebody else's account
   * is an error (`addWayMessage` has the words).
   */
  addGoogle: () => Promise<void>;
  addEmail: (email: string, password: string) => Promise<void>;
  /** The name that shops, riders and the friends of a group order read. A guest can have one as well. */
  rename: (name: string) => Promise<void>;
  /** Signs out; a fresh guest is signed in right after. */
  signOut: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

const codeOf = (err: unknown) => ((err as { code?: string } | null)?.code ?? "").replace("auth/", "");

/** The account that somebody is in. Its page is gone when there is none. */
function currentAccount(): User {
  const user = firebaseAuth().currentUser;
  if (!user) throw new Error("nobody is signed in");
  return user;
}

async function sendPasswordReset(email: string): Promise<void> {
  try {
    await sendPasswordResetEmail(firebaseAuth(), email);
  } catch (err) {
    // Whether an address has an account is not for the asker to know.
    if (codeOf(err) !== "user-not-found") throw err;
  }
}

/** Apple sign-in shows only once it is set up (Apple Developer account, Firebase provider): ADR-0032. */
export const APPLE_SIGN_IN = process.env.NEXT_PUBLIC_APPLE_SIGN_IN === "true";

/** Kept in this browser while a saved account is signed in, so that the end of its sign-in is noticed, also at the next visit. */
const SAVED_KEY = "gudmeal.signed-in.v1";

function savedAccountHere(): boolean {
  try {
    return window.localStorage.getItem(SAVED_KEY) !== null;
  } catch {
    return false; // storage blocked: they go on as a guest, as before
  }
}

function rememberSavedAccount(saved: boolean): void {
  try {
    if (saved) window.localStorage.setItem(SAVED_KEY, "1");
    else window.localStorage.removeItem(SAVED_KEY);
  } catch {
    /* storage blocked */
  }
}

/** What Firebase answers when a sign-in is over for good. Anything else (no connection, too many tries) says nothing about it. */
const SESSION_OVER = ["user-token-expired", "invalid-user-token", "user-not-found", "user-disabled"];

async function idToken(fresh: boolean): Promise<string | null> {
  const auth = firebaseAuth();
  const user = auth.currentUser;
  if (!user) return null;
  try {
    return await user.getIdToken(fresh);
  } catch (err) {
    if (!SESSION_OVER.includes(codeOf(err))) throw err;
    if (auth.currentUser === user) await signOut(auth); // Firebase has usually done it already
    return null;
  }
}

/** How long a renewed token is good enough: when the server refuses a brand-new one, a newer one does not help. */
const RENEWED_MS = 60_000;
let renewing: Promise<string | null> | null = null;
let renewed: { uid: string; at: number } | null = null;

/** One renewal for all the requests that the server refused together, as in the app (`SessionRecheck`). */
function renewToken(): Promise<string | null> {
  renewing ??= (async () => {
    const uid = firebaseAuth().currentUser?.uid;
    const recent = renewed !== null && renewed.uid === uid && Date.now() - renewed.at < RENEWED_MS;
    const token = await idToken(!recent);
    if (!recent && uid && token) renewed = { uid, at: Date.now() };
    return token;
  })().finally(() => { renewing = null; });
  return renewing;
}

type CredentialFrom = (err: Parameters<typeof GoogleAuthProvider.credentialFromError>[0]) => AuthCredential | null;

/** Waits for `work`, but not longer than until somebody stops it. */
function unlessStopped<T>(work: Promise<T>, stop: AbortSignal): Promise<T> {
  return Promise.race([work, new Promise<never>((_, reject) => {
    if (stop.aborted) reject(stop.reason);
    stop.addEventListener("abort", () => reject(stop.reason), { once: true });
  })]);
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [isGuest, setIsGuest] = useState(false);
  const [loading, setLoading] = useState(true);
  const [guestError, setGuestError] = useState<unknown>(null);
  const [sessionEnded, setSessionEnded] = useState(false);
  const [leftGuest, setLeftGuest] = useState(false);
  const [askWhereToDeliver, setAskWhereToDeliver] = useState(false);
  // Firebase changes the user object in place (a name, an address that is confirmed): this makes the page look again.
  const [version, setVersion] = useState(0);
  const guestBusy = useRef(false);

  const queryClient = useQueryClient();

  /** The user object stays the same when a guest is linked: read it again so the page shows the saved account. */
  const sync = useCallback(() => {
    const current = firebaseAuth().currentUser;
    setUser(current);
    setIsGuest(Boolean(current?.isAnonymous));
    setVersion((v) => v + 1);
    if (current) rememberSavedAccount(!current.isAnonymous);
  }, []);

  const signInGuest = useCallback(async () => {
    const auth = firebaseAuth();
    if (guestBusy.current || auth.currentUser) return;
    guestBusy.current = true;
    setGuestError(null);
    try {
      await signInAnonymously(auth);
      setAskWhereToDeliver(true);
    } catch (e) {
      setGuestError(e ?? new Error("guest sign-in failed"));
    } finally {
      guestBusy.current = false;
    }
  }, []);

  useEffect(() => {
    const auth = firebaseAuth();
    let last: { uid: string | null; guest: boolean } | undefined; // undefined until Firebase says who is signed in
    return onIdTokenChanged(auth, (u) => {
      const now = { uid: u?.uid ?? null, guest: Boolean(u?.isAnonymous) };
      if (last && last.uid !== now.uid) {
        // Someone else (or nobody) is signed in now: nothing the last account loaded may stay in memory.
        queryClient.clear();
        setLeftGuest(last.guest && u !== null && !now.guest);
      }
      last = now;
      setUser(u);
      setIsGuest(Boolean(u?.isAnonymous));
      setVersion((v) => v + 1);
      setLoading(false);
      if (u) rememberSavedAccount(!u.isAnonymous);
      const ended = !u && savedAccountHere(); // nobody signed out here
      setSessionEnded(ended);
      // Guest mode (ADR-0032): nobody has to sign in to order, so nobody signed in means a guest, quietly.
      if (!u && !ended) void signInGuest();
    });
  }, [queryClient, signInGuest]);

  // Stable, so API clients made from it (lib/api.ts) do not change on every sign-in state update.
  const getToken = useCallback(() => idToken(false), []);
  const refreshToken = useCallback(async () => {
    await firebaseAuth().currentUser?.getIdToken(true);
  }, []);
  // Stable too: looking tells everybody here that the account was read again, and a page that then looked again would never stop.
  const checkConfirmation = useCallback(async () => {
    const current = firebaseAuth().currentUser;
    if (!current || current.emailVerified) return;
    await reload(current);
    if (!current.emailVerified) return;
    await current.getIdToken(true); // the server reads it there
    sync();
  }, [sync]);

  const value = useMemo<AuthState>(() => {
    /** Adds a way to sign in to an account: the server reads their number and address from the new token. */
    async function addWay(account: User, link: () => Promise<unknown>): Promise<void> {
      await link();
      await account.getIdToken(true);
      sync();
      await queryClient.invalidateQueries({ queryKey: ["profile"] });
    }

    /** Adds a way to sign in to the guest, who keeps their orders. When it already has an account, signs in to that one. */
    async function keepGuest(guest: User, link: () => Promise<unknown>, inUse: string[], credentialFrom: CredentialFrom): Promise<SaveResult> {
      try {
        await addWay(guest, link);
        return "linked";
      } catch (err) {
        const credential = inUse.includes(codeOf(err)) ? credentialFrom(err as Parameters<CredentialFrom>[0]) : null;
        if (!credential) throw err;
        await signInWithCredential(firebaseAuth(), credential); // that account exists: sign in to it (the cart stays)
        sync();
        return "switched";
      }
    }

    async function withProvider(kind: "google" | "apple"): Promise<SaveResult> {
      const auth = firebaseAuth();
      const provider: FirebaseAuthProvider = kind === "google" ? new GoogleAuthProvider() : new OAuthProvider("apple.com");
      const current = auth.currentUser;
      if (!current?.isAnonymous) {
        await signInWithPopup(auth, provider);
        sync();
        return "signed-in";
      }
      // The same as in the app: also when the e-mail address of it has an account already.
      return keepGuest(current, () => linkWithPopup(current, provider), ["credential-already-in-use", "email-already-in-use"],
        kind === "google" ? GoogleAuthProvider.credentialFromError : OAuthProvider.credentialFromError);
    }

    async function sendPhoneCode(phone: string, holder: HTMLElement, stop: AbortSignal, adding: boolean): Promise<ConfirmCode> {
      const auth = firebaseAuth();
      const to = adding ? currentAccount() : auth.currentUser?.isAnonymous ? auth.currentUser : null; // gets the number
      // A new check in an element of its own every time: one that was used can't be drawn again.
      const box = holder.appendChild(document.createElement("div"));
      const check = new RecaptchaVerifier(auth, box, { size: "invisible", badge: "inline" });
      try {
        const sent = await unlessStopped(to ? linkWithPhoneNumber(to, phone, check) : signInWithPhoneNumber(auth, phone, check), stop);
        return async (code) => {
          if (to && adding) {
            await addWay(to, () => sent.confirm(code));
            return "linked";
          }
          if (to) {
            return keepGuest(to, () => sent.confirm(code), ["account-exists-with-different-credential", "credential-already-in-use"],
              PhoneAuthProvider.credentialFromError);
          }
          await sent.confirm(code);
          sync();
          return "signed-in";
        };
      } finally {
        check.clear();
        box.remove();
      }
    }

    return {
      user,
      loading,
      isGuest,
      guestError,
      retryGuest: signInGuest,
      sessionEnded,
      continueAsGuest: async () => {
        rememberSavedAccount(false);
        forgetPhone();
        setSessionEnded(false);
        await signInGuest();
      },
      leftGuest,
      closeLeftGuest: () => setLeftGuest(false),
      askWhereToDeliver,
      askedWhereToDeliver: () => setAskWhereToDeliver(false),
      getToken,
      renewToken,
      refreshToken,
      signIn: async (email, password) => {
        await signInWithEmailAndPassword(firebaseAuth(), email, password);
      },
      sendPasswordReset,
      signUp: async (name, email, password) => {
        const auth = firebaseAuth();
        const current = auth.currentUser;
        const account = current?.isAnonymous
          ? (await linkWithCredential(current, EmailAuthProvider.credential(email, password))).user
          : (await createUserWithEmailAndPassword(auth, email, password)).user;
        await updateProfile(account, { displayName: name });
        await account.getIdToken(true);
        sync();
        // The account is there, also when this does not work: it can be sent again under Account.
        await sendEmailVerification(account).catch(() => undefined);
      },
      sendConfirmation: async () => {
        const current = firebaseAuth().currentUser;
        if (current) await sendEmailVerification(current);
      },
      checkConfirmation,
      signInWithGoogle: () => withProvider("google"),
      signInWithApple: () => withProvider("apple"),
      sendPhoneCode,
      addGoogle: async () => {
        const account = currentAccount();
        await addWay(account, () => linkWithPopup(account, new GoogleAuthProvider()));
      },
      addEmail: async (email, password) => {
        const account = currentAccount();
        await addWay(account, () => linkWithCredential(account, EmailAuthProvider.credential(email, password)));
        // It is added, also when this does not work: it can be sent again under Account.
        if (!account.emailVerified) await sendEmailVerification(account).catch(() => undefined);
      },
      rename: async (name) => {
        const account = currentAccount();
        await updateProfile(account, { displayName: name });
        await account.getIdToken(true); // the server reads it there
        sync();
      },
      signOut: async () => {
        rememberSavedAccount(false); // first: other tabs hear of it at once
        forgetPhone();
        await signOut(firebaseAuth());
      },
    };
    // `version`: the user object is the same one after such a change.
  }, [user, version, loading, isGuest, guestError, sessionEnded, leftGuest, askWhereToDeliver, signInGuest, sync, queryClient, getToken, refreshToken, checkConfirmation]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}

const NOT_CONNECTED = "We couldn't reach the sign-in service. Check your connection and try again.";
const WRONG_CODE = "That code isn't right. Check the text message and try again.";
const OLD_CODE = "That code has expired. Ask for a new one.";
const NOT_A_PERSON = "We couldn't check that you are a person. Reload the page and try again.";
const NOT_THIS_WAY = "This way to sign in is not available right now. Try another one.";

/** What went wrong, in words the person can act on. Anything that is not here is a fault of ours or of the service. */
const PROBLEMS: Record<string, string> = {
  "invalid-credential": "That email and password don't match.",
  "wrong-password": "That email and password don't match.",
  "user-not-found": "That email and password don't match.",
  "missing-password": "Enter your password.",
  "invalid-email": "Enter a valid email address.",
  "missing-email": "Enter a valid email address.",
  "weak-password": "Use at least 6 characters for your password.",
  "password-does-not-meet-requirements": "Choose a stronger password: a longer one, with letters and numbers.",
  "email-already-in-use": "An account with this email already exists. Sign in instead.",
  "credential-already-in-use": "That account is already in use. Sign in to it instead.",
  "account-exists-with-different-credential": "You already have an account with this email address. Sign in the way you did the first time.",
  "provider-already-linked": "Your account has this way to sign in already.",
  "popup-closed-by-user": "Sign-in was cancelled.",
  "cancelled-popup-request": "Sign-in was cancelled.",
  "user-cancelled": "Sign-in was cancelled.",
  "popup-blocked": "Your browser blocked the sign-in window. Allow pop-ups and try again.",
  "invalid-phone-number": INVALID_PHONE,
  "missing-phone-number": INVALID_PHONE,
  "invalid-verification-code": WRONG_CODE,
  "missing-verification-code": WRONG_CODE,
  "code-expired": OLD_CODE,
  "session-expired": OLD_CODE,
  "invalid-verification-id": OLD_CODE,
  "missing-verification-id": OLD_CODE,
  "captcha-check-failed": NOT_A_PERSON,
  "invalid-app-credential": NOT_A_PERSON,
  "missing-app-credential": NOT_A_PERSON,
  "invalid-recaptcha-token": NOT_A_PERSON,
  "missing-recaptcha-token": NOT_A_PERSON,
  "quota-exceeded": "We can't send more text messages right now. Try again later, or sign in another way.",
  "too-many-requests": "Too many tries. Wait a few minutes, then try again.",
  "user-disabled": "This account is switched off. Contact customer care.",
  "user-token-expired": "Your sign-in has ended. Sign in again.",
  "invalid-user-token": "Your sign-in has ended. Sign in again.",
  "requires-recent-login": "Your sign-in is too old for this. Sign out, sign in again, and try once more.",
  "network-request-failed": NOT_CONNECTED,
  timeout: NOT_CONNECTED,
  "operation-not-allowed": NOT_THIS_WAY,
  "admin-restricted-operation": NOT_THIS_WAY,
  "unauthorized-domain": NOT_THIS_WAY,
  "operation-not-supported-in-this-environment": NOT_THIS_WAY,
  "web-storage-unsupported": "Your browser blocks what signing in needs. Allow cookies for this site, or use another browser.",
};

/** `way`: Google, Apple and a phone number have no password that could be wrong. `otherwise`: for what has no words here. */
export function authErrorMessage(
  err: unknown, way: "password" | "other" = "password", otherwise = "We couldn't sign you in. Please try again.",
): string {
  const code = codeOf(err);
  const known = way === "other" && code === "invalid-credential" ? undefined : PROBLEMS[code];
  return known ?? otherwise;
}

/** A way to sign in, as Firebase calls it. */
export type SignInWay = "password" | "phone" | "google.com";

const SOMEBODY_ELSES: Record<SignInWay, string> = {
  password: "This email address already belongs to another Yummy Chops account. Use another one.",
  phone: "This phone number already belongs to another Yummy Chops account. Use another number.",
  "google.com": "This Google account already belongs to another Yummy Chops account. Choose another one.",
};

/** Why another way to sign in could not be added to their account, as in the app. */
export function addWayMessage(err: unknown, way: SignInWay): string {
  const taken = ["credential-already-in-use", "email-already-in-use", "account-exists-with-different-credential"].includes(codeOf(err));
  return taken ? SOMEBODY_ELSES[way] : authErrorMessage(err, "other", "We couldn't add it. Please try again.");
}
