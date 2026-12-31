"use client";

import { ErrorState, Skeleton, cn } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";

/** A private photo (or scanned PDF): it can only be read with a sign-in, so it is fetched as a file and has an address for as
 * long as it is on the page. A press opens it in full size. The `id` changes with the file: an old one is never shown in the
 * place of a new one. */
export function PrivateFile({ id, load, label, pdf = false, className = "max-h-56 w-full" }: {
  id: readonly unknown[]; load: () => Promise<Blob>; label: string; pdf?: boolean; className?: string;
}) {
  const file = useQuery({ queryKey: ["private-file", ...id], queryFn: load, staleTime: Infinity });
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!file.data) return;
    const address = URL.createObjectURL(file.data);
    setUrl(address);
    return () => URL.revokeObjectURL(address);
  }, [file.data]);
  if (!file.data && file.error) return <ErrorState message={file.error.message} onRetry={() => file.refetch()} />;
  if (!url) return <Skeleton className="h-40" />;
  return pdf ? (
    <a href={url} target="_blank" rel="noreferrer" className="inline-flex min-h-11 items-center text-sm font-semibold text-primary-strong underline">Open the PDF</a>
  ) : (
    <a href={url} target="_blank" rel="noreferrer" title="Open in full size" className="block">
      {/* eslint-disable-next-line @next/next/no-img-element -- a private blob URL, not an optimisable image */}
      <img src={url} alt={label} className={cn("rounded-lg border border-border object-contain", className)} />
    </a>
  );
}
