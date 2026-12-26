"use client";

import { ErrorState, Skeleton } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";

/**
 * A photo that is only for this customer: it is fetched with their sign-in, shown from an address that only this page has,
 * and that address is freed again. `id` says which photo it is; a new photo needs a new one.
 */
export function PrivatePhoto({ id, load, alt }: { id: readonly unknown[]; load: () => Promise<Blob>; alt: string }) {
  const photo = useQuery({ queryKey: ["photo", ...id], queryFn: load, staleTime: Infinity, networkMode: "always" });
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!photo.data) return;
    const address = URL.createObjectURL(photo.data);
    setUrl(address);
    return () => URL.revokeObjectURL(address);
  }, [photo.data]);
  if (photo.error) return <ErrorState message={photo.error.message} onRetry={() => photo.refetch()} />;
  if (!url) return <Skeleton className="h-56" />;
  // eslint-disable-next-line @next/next/no-img-element -- a private blob address, not an image that Next.js could optimise
  return <img src={url} alt={alt} className="max-h-[32rem] w-full rounded-lg border border-border object-contain" />;
}
