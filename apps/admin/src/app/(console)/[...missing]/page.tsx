import { notFound } from "next/navigation";

/** An address that no page has. With it the menu stays around `not-found.tsx`: without this page Next.js would show that one alone. */
export default function Missing() {
  notFound();
}
