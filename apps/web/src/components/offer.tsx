import { formatNaira, type PromoBadge } from "@gudmeal/api-client";
import { TicketPercent } from "lucide-react";
import Link from "next/link";
import { CopyButton } from "./copy-button";

/** A shop's offer on its card, with the code that it needs. An offer without a text of its own has only the code. */
export function OfferTag({ offer: { code, label } }: { offer: PromoBadge }) {
  return (
    <span className="inline-block max-w-full break-words rounded-md bg-primary px-2 py-1 text-left text-xs font-bold text-on-primary">
      {label !== code && <span className="block">{label}</span>}
      <span className="block">Code: {code}</span>
    </span>
  );
}

/** One offer of a shop: what it is, and its code to copy. `here`: on the shop's own page, which needs no link to it. */
export function OfferLine({ shop, offer: { code, label, min_subtotal_kobo: least = 0 }, here = false }: {
  shop: { id: string; name: string }; offer: PromoBadge; here?: boolean;
}) {
  const what = label === code ? "" : /[.!?]$/.test(label) ? `${label} ` : `${label}. `; // our team writes it with a full stop or without
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-lg bg-primary-soft p-3 text-sm">
      <TicketPercent className="size-5 shrink-0 text-primary-strong" aria-hidden="true" />
      <div className="min-w-0 flex-1 basis-40">
        {!here && (
          <Link href={`/restaurants/${shop.id}`} className="inline-flex min-h-11 max-w-full items-center font-bold underline">
            <span className="min-w-0 break-words">{shop.name}</span>
          </Link>
        )}
        <p className="break-words">
          {what}Type <strong>{code}</strong> at checkout.{least > 0 && ` It works on orders of ${formatNaira(least)} or more, before delivery and fees.`}
        </p>
      </div>
      <CopyButton text={code} label="Copy code" />
    </div>
  );
}
