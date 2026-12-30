"use client";

import { ApiError } from "@gudmeal/api-client";
import { Button, ErrorState } from "@gudmeal/ui";
import Link from "next/link";
import { LONG_LABEL } from "@/components/order-parts";

/**
 * Something is sold out, the shop takes no orders now, or a choice of a dish is not on its menu any more (then the server
 * names the choice): nobody pays for what they can't get, and asking again does not help.
 */
export const isSoldOut = (error: Error): error is ApiError =>
  error instanceof ApiError && (error.code === "no_longer_available" || error.code === "item_unavailable"
    || (error.code === "validation_failed" && Boolean(error.details.choice_id ?? error.details.group_id)));

/** Some vouchers are refused with the price, and some only when the order is made: with the phone number on it, or used up. */
export const isAboutVoucher = (error: Error | null | undefined): error is ApiError =>
  error instanceof ApiError && error.code === "voucher_invalid";

/** Asking again may bring another answer: there was no connection, it was asked too often, or the fault is ours. */
const mayPass = (error: Error) => !(error instanceof ApiError) || error.status === 0 || error.status === 429 || error.status >= 500;

/**
 * Why an order can't be priced, placed or paid, in the server's words, with the way on. `title`: what stands above a clear no,
 * where nothing went wrong; `toCart`: back to the cart it came from; `onRetry`: asks again, where that may help;
 * `withoutVoucher`: takes off the voucher that was refused.
 */
export function PayProblem({ error, title, toCart, onRetry, withoutVoucher }: {
  error: Error; title?: string; toCart?: (problem: ApiError) => void; onRetry?: () => void; withoutVoucher?: () => void;
}) {
  const blocked = error instanceof ApiError && error.code === "account_blocked";
  const voucher = Boolean(withoutVoucher) && isAboutVoucher(error);
  if (!blocked && !voucher && !isSoldOut(error)) {
    return mayPass(error) ? <ErrorState message={error.message} onRetry={onRetry} /> : <ErrorState title={title} message={error.message} />;
  }
  return (
    <div role="alert" className="flex flex-col items-start gap-3 rounded-lg border border-danger/30 bg-surface p-4 text-sm">
      <p className="font-semibold">{error.message}</p>
      {blocked && (
        <Link href="/support" className="inline-flex min-h-11 items-center justify-center rounded-full bg-primary px-5 py-2 font-semibold text-on-primary hover:bg-primary-strong">
          Write to Support
        </Link>
      )}
      {voucher && <Button variant="outline" className={`min-h-11 ${LONG_LABEL}`} onClick={withoutVoucher}>Continue without it</Button>}
      {!blocked && toCart && isSoldOut(error) && <Button className={`min-h-11 ${LONG_LABEL}`} onClick={() => toCart(error)}>Back to the cart</Button>}
    </div>
  );
}

/** What is wrong with the booking of a package, above its button. Only a blocked account needs more than the words. */
export function BookingProblem({ error }: { error: ApiError | string }) {
  if (typeof error !== "string" && error.code === "account_blocked") return <div className="mb-2"><PayProblem error={error} /></div>;
  return <p role="alert" className="mb-2 text-sm font-semibold text-danger">{typeof error === "string" ? error : error.message}</p>;
}
