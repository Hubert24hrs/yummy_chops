"use client";

import Link from "next/link";
import { useAuth } from "@/lib/auth";

/** The way on this website. Whoever is signed in goes straight to Profile; a guest has nothing to delete there and signs in first. */
export function OnTheWebsite() {
  const { user, isGuest } = useAuth();
  const link = "font-semibold text-primary";
  const signedIn = Boolean(user) && !isGuest;
  return (
    <>
      {!signedIn && <><Link href="/login?next=/account" className={link}>sign in</Link>, </>}
      open {signedIn ? <Link href="/account" className={link}>Profile</Link> : <strong className="text-text">Profile</strong>}, press{" "}
      <strong className="text-text">Delete my account</strong> and confirm.
    </>
  );
}
