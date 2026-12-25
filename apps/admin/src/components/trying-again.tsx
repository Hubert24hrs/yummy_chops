/** A page that can't ask the server says so: what it still shows may be old. */
export function TryingAgain({ what }: { what: string }) {
  return <p role="status" className="mb-4 rounded-md bg-accent-soft p-3 text-sm">{what} can&apos;t be checked right now. Trying again…</p>;
}
