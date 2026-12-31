"use client";

import {
  GoogleAuthProvider,
  createUserWithEmailAndPassword,
  onIdTokenChanged,
  sendPasswordResetEmail,
  signInWithEmailAndPassword,
  signInWithPopup,
  signOut,
  updateProfile,
  type User,
} from "firebase/auth";
import { useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { firebaseAuth } from "./firebase";

interface AuthState {
  user: User | null;
  loading: boolean;
  getToken: () => Promise<string | null>;
  /** After the server refused the token: a new one, or null when the sign-in has ended. */
  renewToken: () => Promise<string | null>;
  /** Fetches a new sign-in token, e.g. after a new branch was added to the shops this account manages. */
  refreshToken: () => Promise<void>;
  signIn: (email: string, password: string) => Promise<void>;
  /** Emails a link to choose a new password; quiet when the address has no account. */
  sendPasswordReset: (email: string) => Promise<void>;
  signUp: (name: string, email: string, password: string) => Promise<void>;
  signInWithGoogle: () => Promise<void>;
  signOut: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

async function sendPasswordReset(email: string): Promise<void> {
  try {
    await sendPasswordResetEmail(firebaseAuth(), email);
  } catch (err) {
    // Whether an address has an account is not for the asker to know.
    if (!((err as { code?: string })?.code ?? "").includes("user-not-found")) throw err;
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
    if (!SESSION_OVER.includes(((err as { code?: string } | null)?.code ?? "").replace("auth/", ""))) throw err;
    if (auth.currentUser === user) await signOut(auth); // Firebase has usually done it already
    return null;
  }
}

/** How long a renewed token is good enough: when the server refuses a brand-new one, a newer one does not help. */
const RENEWED_MS = 60_000;
let renewing: Promise<string | null> | null = null;
let renewed: { uid: string; at: number } | null = null;

/** One renewal for all the requests that the server refused together: the bell and the pages ask again and again. */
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

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  const queryClient = useQueryClient();

  useEffect(() => {
    const auth = firebaseAuth();
    let uid: string | null | undefined; // undefined until Firebase says who is signed in
    return onIdTokenChanged(auth, (u) => {
      // Someone else (or nobody) is signed in now: nothing the last account loaded may stay in memory.
      if (uid !== undefined && uid !== (u?.uid ?? null)) queryClient.clear();
      uid = u?.uid ?? null;
      setUser(u);
      setLoading(false);
    });
  }, [queryClient]);

  const value = useMemo<AuthState>(() => ({
    user,
    loading,
    getToken: () => idToken(false),
    renewToken,
    refreshToken: async () => {
      await firebaseAuth().currentUser?.getIdToken(true);
    },
    signIn: async (email, password) => {
      await signInWithEmailAndPassword(firebaseAuth(), email, password);
    },
    sendPasswordReset,
    signUp: async (name, email, password) => {
      const cred = await createUserWithEmailAndPassword(firebaseAuth(), email, password);
      await updateProfile(cred.user, { displayName: name });
      await cred.user.getIdToken(true);
    },
    signInWithGoogle: async () => {
      await signInWithPopup(firebaseAuth(), new GoogleAuthProvider());
    },
    signOut: () => signOut(firebaseAuth()),
  }), [user, loading]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}

/** `google`: that way has no password which could be wrong. */
export function authErrorMessage(err: unknown, google = false): string {
  const code = (err as { code?: string })?.code ?? "";
  if (!google && (code.includes("invalid-credential") || code.includes("wrong-password") || code.includes("user-not-found"))) {
    return "That email and password don't match.";
  }
  if (code.includes("email-already-in-use")) return "An account with this email already exists.";
  if (code.includes("weak-password")) return "Use at least 6 characters for your password.";
  if (code.includes("network-request-failed")) return "We couldn't reach the sign-in service. Check your connection and try again.";
  if (code.includes("popup-closed") || code.includes("cancelled-popup")) return "Sign-in was cancelled.";
  if (code.includes("popup-blocked")) return "Your browser blocked the sign-in window. Allow pop-ups and try again.";
  if (code.includes("too-many-requests")) return "Too many tries. Wait a few minutes, then try again.";
  if (code.includes("user-disabled")) return "This account is switched off. Contact customer care.";
  if (code.includes("operation-not-allowed") || code.includes("unauthorized-domain")) return "This way to sign in is not available right now. Try the other one.";
  return "We couldn't sign you in. Please try again.";
}
