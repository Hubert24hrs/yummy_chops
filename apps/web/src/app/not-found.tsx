import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = { title: "We can't find this page" };

export default function NotFound() {
  const link = "inline-flex min-h-11 items-center font-semibold text-primary underline";
  return (
    <div className="container-page flex flex-col items-center gap-4 py-24 text-center">
      <h1 className="font-display text-3xl">We can&apos;t find this page</h1>
      <p className="max-w-sm text-sm text-muted">The address may have a mistake in it, or the page is not there any more.</p>
      <p className="flex flex-wrap justify-center gap-x-6">
        <Link href="/" className={link}>Home</Link>
        <Link href="/orders" className={link}>Orders</Link>
      </p>
    </div>
  );
}
