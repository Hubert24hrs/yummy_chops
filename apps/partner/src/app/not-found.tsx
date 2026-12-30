import { Logo } from "@gudmeal/ui";
import Link from "next/link";

export default function NotFound() {
  return (
    <div className="mx-auto flex max-w-lg flex-col items-center gap-4 px-4 py-24 text-center">
      <Logo />
      <h1 className="font-display text-2xl">There is no page at this address</h1>
      <Link href="/" className="inline-flex min-h-11 items-center font-semibold text-primary underline">Go to the start page</Link>
    </div>
  );
}
