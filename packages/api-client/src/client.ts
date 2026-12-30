import type * as T from "./types";

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export interface ClientOptions {
  baseUrl: string;
  /** Returns a fresh Firebase ID token, or null when signed out. */
  getToken?: () => Promise<string | null>;
  /** Returns an App Check token when App Check is enabled. */
  getAppCheckToken?: () => Promise<string | null>;
  fetchImpl?: typeof fetch;
}

type Query = Record<string, string | number | boolean | null | undefined | string[]>;

/** How long an answer may take to begin before a page stops waiting for it. */
const ANSWER_MS = 30_000;

/** Nothing came back. */
const unreachable = () => new ApiError(0, "network_error", "We couldn't reach Yummy Chops. Check your connection and try again.");

/** The API said no. Its words are for the reader, only not those of its limit on requests (429). */
function refused(status: number, error: { code?: string; message?: string; details?: Record<string, unknown> } | undefined, otherwise: string): ApiError {
  const message = error?.code === "rate_limited" ? "Too many tries. Please wait a moment." : error?.message;
  return new ApiError(status, error?.code ?? "error", message ?? otherwise, error?.details ?? {});
}

export function newIdempotencyKey(prefix = "gm"): string {
  const rand = typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID().replace(/-/g, "")
    : Math.random().toString(36).slice(2) + Date.now().toString(36);
  return `${prefix}-${rand}`;
}

/**
 * True when the API has not decided about a request yet: nothing came back, what came back was not the API's own
 * answer (an error page from a proxy), or the server failed (5xx); the first try is still being worked on ("conflict");
 * or it was not looked at (signed out, too many tries). Sending it again with the same key is then safe. The apps do the
 * same (`isFinalAnswer` in mobile/core).
 */
function isUndecided(error: unknown): boolean {
  if (!(error instanceof ApiError)) return true;
  return error.status === 0 || error.status >= 500 || [401, 429].includes(error.status) || ["conflict", "bad_response"].includes(error.code);
}

/**
 * Sends requests that must not happen twice (orders, payments, payouts), each with an Idempotency-Key.
 *
 * The API keeps its answer under the key: the same key with the same body gets that answer again, and the same key
 * with another body is refused. So the key belongs to the request body:
 * - the same body again after a network error or a server failure (5xx) keeps its key, so trying again cannot do
 *   the thing twice, however often it is tried;
 * - another body, or the same body after the API decided (done, or refused with a 4xx), gets a new key, so a
 *   corrected request is a new request and a refusal is not repeated for ever.
 *
 * `const send = idempotentCalls("redeem"); await send({ points }, (key) => api.rewards.redeem(points, key));`
 */
export function idempotentCalls(prefix = "gm") {
  let pending: { body: string; key: string } | null = null;
  return async function send<R>(body: unknown, call: (key: string) => Promise<R>): Promise<R> {
    const text = JSON.stringify(body) ?? "";
    if (pending?.body !== text) pending = { body: text, key: newIdempotencyKey(prefix) };
    const mine = pending;
    try {
      const result = await call(mine.key);
      if (pending === mine) pending = null;
      return result;
    } catch (error) {
      if (pending === mine && !isUndecided(error)) pending = null;
      throw error;
    }
  };
}

export function createApi(opts: ClientOptions) {
  const base = opts.baseUrl.replace(/\/$/, "");
  const doFetch = opts.fetchImpl ?? fetch;

  /** The signed-in user's token. It is renewed every hour, which needs a connection too. */
  async function idToken(): Promise<string | null> {
    try {
      return (await opts.getToken?.()) ?? null;
    } catch (error) {
      throw (error as { code?: string } | null)?.code === "auth/network-request-failed" ? unreachable() : error;
    }
  }

  /**
   * The API's answer. A question is given up when no answer begins: on a line that is there but carries nothing a browser
   * waits for minutes, and a page that asks again and again would stand still without a word. A change is never cut off,
   * since nobody could tell whether it was made. Nor is a question on a server: there React shares it among the parts of
   * a page, but only without a signal.
   */
  async function answer(url: URL, init: RequestInit): Promise<Response> {
    const stop = init.method === "GET" && typeof window !== "undefined" ? new AbortController() : undefined;
    const timer = stop && setTimeout(() => stop.abort(), ANSWER_MS);
    try {
      return await doFetch(url, stop ? { ...init, signal: stop.signal } : init);
    } catch {
      throw unreachable();
    } finally {
      clearTimeout(timer);
    }
  }

  async function request<R>(method: string, path: string, init: { body?: unknown; query?: Query; idempotencyKey?: string; auth?: boolean } = {}): Promise<R> {
    const url = new URL(base + path);
    for (const [k, v] of Object.entries(init.query ?? {})) {
      if (v === undefined || v === null || v === "") continue;
      if (Array.isArray(v)) v.forEach((x) => url.searchParams.append(k, x));
      else url.searchParams.set(k, String(v));
    }
    const headers: Record<string, string> = { Accept: "application/json" };
    if (init.body !== undefined) headers["Content-Type"] = "application/json";
    if (init.idempotencyKey) headers["Idempotency-Key"] = init.idempotencyKey;
    if (init.auth !== false) {
      const token = await idToken();
      if (token) headers.Authorization = `Bearer ${token}`;
    }
    if (opts.getAppCheckToken) {
      const ac = await opts.getAppCheckToken();
      if (ac) headers["X-Firebase-AppCheck"] = ac;
    }
    const res = await answer(url, { method, headers, body: init.body === undefined ? undefined : JSON.stringify(init.body) });
    if (res.status === 204) return undefined as R;
    const text = await res.text().catch(() => { throw unreachable(); }); // it broke off
    let data;
    try {
      data = text ? JSON.parse(text) : undefined;
    } catch {
      // Not JSON: an error page from the host or a proxy in front of the API. A plain message, never the parser's.
      throw new ApiError(res.status, "bad_response", "Yummy Chops sent an answer we couldn't read. Please try again in a moment.");
    }
    if (!res.ok) throw refused(res.status, data?.error, typeof data?.detail === "string" ? data.detail : "Something went wrong");
    return data as R;
  }

  /** A private file (a rider's KYC photo or scan) as a Blob, fetched with the signed-in user's token. */
  async function file(path: string): Promise<Blob> {
    const headers: Record<string, string> = {};
    const token = await idToken();
    if (token) headers.Authorization = `Bearer ${token}`;
    if (opts.getAppCheckToken) {
      const ac = await opts.getAppCheckToken();
      if (ac) headers["X-Firebase-AppCheck"] = ac;
    }
    const res = await answer(new URL(base + path), { method: "GET", headers });
    if (!res.ok) {
      let err: { code?: string; message?: string } | undefined;
      try {
        err = JSON.parse(await res.text())?.error;
      } catch {
        // not JSON: keep the generic message
      }
      throw refused(res.status, err, "Could not load the file");
    }
    return res.blob().catch(() => { throw unreachable(); });
  }

  const get = <R>(path: string, query?: Query, auth = true) => request<R>("GET", path, { query, auth });
  const post = <R>(path: string, body: unknown = {}, idempotencyKey?: string) =>
    request<R>("POST", path, { body, idempotencyKey });
  const put = <R>(path: string, body: unknown) => request<R>("PUT", path, { body });
  const patch = <R>(path: string, body: unknown) => request<R>("PATCH", path, { body });
  const del = <R>(path: string) => request<R>("DELETE", path);

  return {
    request,
    catalog: {
      restaurants: (q: {
        lat?: number; lng?: number; cuisine?: string; q?: string; open_now?: boolean; sort?: string; limit?: number;
        vertical?: T.MerchantVertical | "all"; city?: string; category?: string; pickup?: boolean;
        /** Only rated shops from here up; 1 (₦) to 4; and, only with `lat` and `lng`, how far and how long at most. */
        min_rating?: number; price_level?: string[]; max_km?: number; max_minutes?: number;
        /** These shops only, comma separated: somebody's favourites. */
        ids?: string;
      } = {}) => get<T.RestaurantCard[]>("/v1/restaurants", q, false),
      services: (city?: string) => get<T.ServiceInfo[]>("/v1/services", city ? { city } : undefined, false),
      categories: (vertical: T.MerchantVertical, city?: string) =>
        get<T.BrowseCategory[]>(`/v1/services/${vertical}/categories`, city ? { city } : undefined, false),
      areas: (city?: string) => get<T.PlaceArea[]>("/v1/places/areas", city ? { city } : undefined, false),
      resolvePlace: (q: string, city?: string) => get<T.PlaceArea>("/v1/places/resolve", { q, ...(city ? { city } : {}) }, false),
      restaurant: (id: string, loc?: { lat: number; lng: number }) => get<T.RestaurantDetail>(`/v1/restaurants/${id}`, loc, false),
      /** With the address, or at least its city, only what is sold there. */
      search: (q: string, loc?: { lat: number; lng: number }, vertical?: T.MerchantVertical, city?: string) =>
        get<{
          items: {
            item: T.MenuItem; restaurant_id: string; restaurant_name: string; vertical?: T.MerchantVertical; distance_km?: number | null;
          }[];
          restaurants: T.RestaurantCard[];
        }>("/v1/search", { q, ...loc, ...(vertical ? { vertical } : {}), ...(city ? { city } : {}) }, false),
      cuisines: () => get<{ name: string; restaurants: number }[]>("/v1/cuisines", undefined, false),
      /** Hero dishes for the Discover carousel; with lat/lng each dish carries its delivery fee and ETA. */
      discover: (q: { city?: string; lat?: number; lng?: number; limit?: number } = {}) =>
        get<T.DiscoverFeed>("/v1/discover/dishes", q, false),
      publicConfig: () => get<Record<string, unknown>>("/v1/config/public", undefined, false),
    },
    /** The banks an account can be at. */
    banks: () => get<T.Bank[]>("/v1/banks"),
    /** Address search and distances. Google runs behind the API (no key in browsers); without it, estimates. */
    places: {
      suggestions: (q: string, session: string, near?: T.GeoPoint, city?: string) =>
        get<{ suggestions: T.PlaceSuggestion[]; provider: "google" | "local" }>("/v1/places/autocomplete", { q, session, ...near, city }),
      details: (placeId: string, session?: string) => get<T.PlaceLookup>("/v1/places/details", { place_id: placeId, session }),
      reverse: (point: T.GeoPoint) => get<T.PlaceLookup>("/v1/places/reverse", { ...point }),
      estimates: (restaurantIds: string[], to: T.GeoPoint) =>
        get<{ estimates: T.DeliveryEstimate[]; provider: "google" | "local" }>("/v1/delivery/estimates", {
          restaurant_ids: restaurantIds.slice(0, 10).join(","), ...to,
        }),
    },
    me: {
      get: () => get<T.Me>("/v1/me"),
      profile: () => get<T.CustomerProfile>("/v1/me/profile"),
      /** What is left out stays as it is, also inside `notices`. */
      updateProfile: (data: Partial<Omit<T.CustomerProfile, "notices">> & { notices?: Partial<T.NoticeChoices> }) =>
        patch<T.CustomerProfile>("/v1/me/profile", data),
      addresses: () => get<T.SavedAddress[]>("/v1/me/addresses"),
      addAddress: (a: T.DeliveryAddress) => post<T.SavedAddress>("/v1/me/addresses", a),
      updateAddress: (id: string, a: T.DeliveryAddress) => put<T.SavedAddress>(`/v1/me/addresses/${id}`, a),
      deleteAddress: (id: string) => del<void>(`/v1/me/addresses/${id}`),
      setFavourite: (rid: string, favourite: boolean) => put<T.CustomerProfile>(`/v1/me/favourites/${rid}`, { favourite }),
      /** Dishes from what this person orders and likes; an empty list while there is nothing to go by. */
      forYou: (q: { lat?: number; lng?: number; city?: string; limit?: number } = {}) => get<T.DiscoverSection>("/v1/me/for-you", q),
      /** The newest 50 of this website: a shop's on the partner site ("shop"), a rider's only in the rider app. */
      notifications: (app: "customer" | "shop" = "customer") => get<T.PersonalNotice[]>("/v1/me/notifications", { app }),
      unreadNotifications: (app: "customer" | "shop" = "customer") => get<{ unread: number }>("/v1/me/notifications/unread", { app }),
      /** Without `ids`: all of them. */
      readNotifications: (ids?: string[], app: "customer" | "shop" = "customer") =>
        post<{ unread: number }>("/v1/me/notifications/read", { ids, app }),
      /** This browser hears of new orders: `installation_id` is its Firebase messaging token. */
      registerDevice: (installation_id: string) => post<void>("/v1/me/devices", { installation_id, app: "shop", platform: "web" }),
      forgetDevice: (installation_id: string) => post<void>("/v1/me/devices/forget", { installation_id }),
      /** Delete the signed-in customer's account (ADR-0035). A 409 ApiError carries the reason in plain English. */
      /** Resolves when the account could be deleted now; throws the API's reason (409) when it cannot be yet. */
      checkAccountDeletion: () => get<void>("/v1/me/deletion-check"),
      deleteAccount: () => del<{ deleted: boolean }>("/v1/me"),
    },
    receipts: {
      /** The receipts the customer has printed, newest first. */
      list: (limit = 50) => get<T.Receipt[]>("/v1/receipts", { limit }),
    },
    orders: {
      quote: (req: T.QuoteRequest) => post<T.Quote>("/v1/quotes", req),
      getQuote: (id: string) => get<T.Quote>(`/v1/quotes/${id}`),
      create: (quoteId: string, key: string, channel: "web" | "app" = "web", contact_phone?: string) =>
        post<T.Order>("/v1/orders", { quote_id: quoteId, channel, contact_phone }, key),
      /** Starts the payment of an order: the customer pays on the secure page the answer names. */
      checkout: (orderId: string, key: string) => post<T.CheckoutResult>(`/v1/orders/${orderId}/checkout`, {}, key),
      /** One payment for several orders (a cart with items from several shops: one order per shop). */
      checkoutMany: (orderIds: string[], key: string) => post<T.MultiCheckoutResult>("/v1/checkouts", { order_ids: orderIds }, key),
      list: (limit = 20) => get<T.Order[]>("/v1/orders", { limit }),
      get: (id: string) => get<T.Order>(`/v1/orders/${id}`),
      /** The receipt of a paid order; 409 `order_not_paid` until it is paid. */
      receipt: (id: string) => get<T.Receipt>(`/v1/orders/${id}/receipt`),
      /** The customer pressed PRINT: keeps the receipt under "My receipts" and counts the print. */
      printReceipt: (id: string) => post<T.Receipt>(`/v1/orders/${id}/receipt`, {}),
      events: (id: string) => get<T.OrderEvent[]>(`/v1/orders/${id}/events`),
      codes: (id: string) => get<{ delivery_code: string | null; pickup_code: string | null }>(`/v1/orders/${id}/codes`),
      tracking: (id: string) => get<T.Tracking>(`/v1/orders/${id}/tracking`),
      cancel: (id: string, reason?: string) => post<T.Order>(`/v1/orders/${id}/cancel`, { reason }),
      /** How the rider finds the customer, until it is delivered. What is left out stays as it is; "" clears the instructions. */
      updateInstructions: (id: string, body: {
        instructions?: string; contact_phone?: string; estate?: string; building?: string; gate?: string;
      }) => patch<T.Order>(`/v1/orders/${id}/instructions`, body),
      /** What comes back, one row per refund (in a split bill only the reader's own). Empty when there is none. */
      refunds: (id: string) => get<T.CustomerRefund[]>(`/v1/orders/${id}/refunds`),
      /** Where a refund goes that the bank could not send by itself (`needs_details`): first whose account it is, then with
       * `confirm` it is sent. */
      refundBankDetails: (id: string, refundId: string, body: T.BankDetails) =>
        post<T.BankDetailsAnswer<T.CustomerRefund>>(`/v1/orders/${id}/refunds/${refundId}/bank-details`, body),
      /** What to do about something that is sold out. 409 `already_decided` when it was too late: read the order again. */
      answerChange: (id: string, changeId: string, answer: T.ChangeAnswer) =>
        post<T.Order>(`/v1/orders/${id}/changes/${changeId}`, { answer }),
      /** The rider's photo of what they handed over (`photo_at`). */
      photo: (id: string) => file(`/v1/orders/${id}/photo`),
      /** "I did not receive this order". */
      dispute: (id: string, reason?: string) => post<T.Order>(`/v1/orders/${id}/dispute`, { reason }),
      review: (id: string, body: { food_rating: number; delivery_rating?: number; comment?: string }) =>
        post(`/v1/orders/${id}/review`, body),
      /** "Order again": today's price for what the shop still sells. `missing` names the rest; with nothing left it is refused. */
      reorder: (id: string, delivery_address?: T.DeliveryAddress) =>
        post<T.Quote & { missing?: string[] }>(`/v1/orders/${id}/reorder`, { delivery_address }),
      /** The same, for the cart: nothing is quoted, so it also works while the shop is closed. */
      reorderLines: (id: string) => post<T.ReorderLines>(`/v1/orders/${id}/reorder`, { cart_only: true }),
      payments: (id: string) => get<T.PaymentView[]>(`/v1/orders/${id}/payments`),
      summary: () => get<T.OrderSummary>("/v1/me/order-summary"),
    },
    parcels: {
      quote: (req: T.ParcelQuoteRequest) => post<T.ParcelQuote>("/v1/parcels/quotes", req),
      getQuote: (id: string) => get<T.ParcelQuote>(`/v1/parcels/quotes/${id}`),
      book: (quoteId: string, key: string, channel: "web" | "app" = "web") =>
        post<T.Order>("/v1/parcels", { quote_id: quoteId, channel }, key),
    },
    waybills: {
      origins: () => get<T.WaybillOrigin[]>("/v1/waybill/origins", undefined, false),
      destinations: (origin: string) => get<T.WaybillDestinations>("/v1/waybill/destinations", { origin }, false),
      quote: (req: T.WaybillQuoteRequest) => post<T.WaybillQuote>("/v1/waybills/quotes", req),
      book: (quoteId: string, key: string, channel: "web" | "app" = "web") =>
        post<T.Order>("/v1/waybills", { quote_id: quoteId, channel }, key),
      track: (code: string) => get<T.WaybillTracking>(`/v1/track/${encodeURIComponent(code.trim().toUpperCase())}`, undefined, false),
    },
    payments: {
      verify: (reference: string) => post<T.PaymentView>("/v1/payments/verify", { reference }),
    },
    plus: {
      get: () => get<T.PlusOverview>("/v1/plus"),
      /** Starts the payment of one period, to join or to renew; the membership starts when it is paid. */
      subscribe: (key: string) => post<T.PlusSubscribeResult>("/v1/plus/subscribe", {}, key),
    },
    rewards: {
      get: () => get<T.RewardsOverview>("/v1/rewards"),
      vouchers: () => get<T.RewardVoucher[]>("/v1/rewards/vouchers"),
      applyReferral: (code: string) =>
        post<{ applied: boolean; voucher: T.RewardVoucher | null }>("/v1/rewards/referral", { code }),
      redeem: (points: number, key: string) =>
        post<{ voucher: T.RewardVoucher; points: number }>("/v1/rewards/redeem", { points }, key),
    },
    groups: {
      mine: () => get<T.GroupOrder[]>("/v1/group-orders"),
      create: (body: T.GroupCreateRequest) => post<T.GroupOrder>("/v1/group-orders", body),
      /** `name`: as in `GroupCreateRequest`. */
      join: (code: string, name?: string) => post<T.GroupOrder>("/v1/group-orders/join", { code, name }),
      get: (id: string) => get<T.GroupOrder>(`/v1/group-orders/${id}`),
      setLines: (id: string, lines: T.CartLine[]) => put<T.GroupOrder>(`/v1/group-orders/${id}/lines`, { lines }),
      setReady: (id: string, ready: boolean) => put<T.GroupOrder>(`/v1/group-orders/${id}/ready`, { ready }),
      setSplitMode: (id: string, split_mode: T.SplitMode) =>
        put<T.GroupOrder>(`/v1/group-orders/${id}/settings`, { split_mode }),
      lock: (id: string) => post<T.GroupOrder>(`/v1/group-orders/${id}/lock`),
      unlock: (id: string) => post<T.GroupOrder>(`/v1/group-orders/${id}/unlock`),
      removeMember: (id: string, uid: string) =>
        del<T.GroupOrder | { left: true }>(`/v1/group-orders/${id}/members/${uid}`),
      checkout: (id: string, key: string, body: {
        voucher_code?: string; contact_phone?: string; channel?: "web" | "app"; if_unavailable?: T.IfUnavailable;
      } = {}) =>
        post<T.GroupOrder>(`/v1/group-orders/${id}/checkout`, { channel: "web", ...body }, key),
      pay: (id: string, key: string, body: { cover_rest?: boolean } = {}) =>
        post<T.GroupPayResult>(`/v1/group-orders/${id}/pay`, body, key),
      cancel: (id: string) => post<T.GroupOrder>(`/v1/group-orders/${id}/cancel`),
    },
    whatsapp: {
      status: () => get<T.WhatsAppStatus>("/v1/me/whatsapp"),
      linkCode: () => post<T.WhatsAppLinkCode>("/v1/me/whatsapp/link-code"),
      disconnect: () => del<T.WhatsAppStatus>("/v1/me/whatsapp"),
    },
    mealPlans: (body: { budget_kobo: number; party_size: number; location: T.GeoPoint; deliver_by?: string | null }) =>
      post<T.MealPlanResult>("/v1/meal-plans", body),
    /** Requests to our team (ADR-0042). Everything but the list and the photos answers with the request. */
    support: {
      /** Sent twice within ten minutes it is the same request. */
      open: (body: T.NewTicket) => post<T.MyTicket>("/v1/support/tickets", { channel: "web", ...body }),
      get: (id: string) => get<T.MyTicket>(`/v1/support/tickets/${id}`),
      reply: (id: string, text: string) => post<T.MyTicket>(`/v1/support/tickets/${id}/reply`, { text }),
      /** `data` is base64 or a data: URL (JPEG, PNG or WebP, at most 5 MB). */
      addPhoto: (id: string, data: string) => post<T.MyTicket>(`/v1/support/tickets/${id}/photos`, { data }),
      /** For whoever sent it, and for our team. The photos are numbered from 0. */
      photo: (id: string, n: number) => file(`/v1/support/tickets/${id}/photos/${n}`),
      escalate: (id: string, reason: string) => post<T.MyTicket>(`/v1/support/tickets/${id}/escalate`, { reason }),
      reopen: (id: string, text: string) => post<T.MyTicket>(`/v1/support/tickets/${id}/reopen`, { text }),
      rate: (id: string, stars: number, comment?: string) => post<T.MyTicket>(`/v1/support/tickets/${id}/rating`, { stars, comment }),
      /** Reports something Yummy, the AI assistant, wrote: the team gets the answer with the question. */
      reportAnswer: (body: { reason: "offensive" | "wrong" | "other"; answer: string; question?: string }) =>
        post<T.MyTicket>("/v1/support/answer-reports", { channel: "web", ...body }),
      mine: (role?: "customer" | "rider" | "shop") => get<T.MyTicket[]>("/v1/support/tickets", { role }),
    },
    applications: {
      restaurant: (body: Record<string, unknown>) => post<T.Application>("/v1/applications/restaurant", body),
      rider: (body: Record<string, unknown>) => post<T.Application>("/v1/applications/rider", body),
      mine: () => get<T.Application[]>("/v1/applications/mine"),
    },
    /** A rider's own KYC (ADR-0039): the kind of ID and one photo of it, the same as in the rider app. */
    riderKyc: {
      get: () => get<T.RiderKyc>("/v1/rider/kyc"),
      update: (details: { id_type: T.RiderIdType }) => put<T.RiderKyc>("/v1/rider/kyc", details),
      /** The photo of the ID: `data` is base64 or a data: URL (at most 5 MB); the API checks what it really is. */
      upload: (data: string) => post<T.RiderKyc>("/v1/rider/kyc/documents/id_card", { data }),
      document: () => file("/v1/rider/kyc/documents/id_card"),
      submit: () => post<T.RiderKyc>("/v1/rider/kyc/submit"),
    },
    /** A rider's delivery. */
    rider: {
      /** At the shop (or the sender's), or outside the customer's door: they hear of it. */
      arrived: (orderId: string, where: "shop" | "door") => post<T.RiderOrder>(`/v1/rider/deliveries/${orderId}/arrived`, { where }),
      /** Something is in the way: the team sees it at once, and `text` says what to do next. */
      report: (orderId: string, kind: T.RiderReportKind, note?: string) =>
        post<{ ticket_id: string; text: string }>(`/v1/rider/deliveries/${orderId}/report`, { kind, note }),
    },
    partner: {
      restaurants: () => get<{ restaurant: T.Restaurant; role: string }[]>("/v1/partner/restaurants"),
      /** The owner's business: its ID, branches and bank account (docs/adr/0028-business-branches-and-split-payments.md). */
      business: () => get<T.MyBusinesses>("/v1/partner/business"),
      claimBusiness: (restaurant_id: string) => post<T.Business>("/v1/partner/business", { restaurant_id }),
      addBranch: (bid: string, branch: T.BranchInput) => post<T.Business>(`/v1/partner/business/${bid}/branches`, branch),
      updateBranch: (bid: string, rid: string, body: { branch_name?: string | null; manager_phone?: string | null }) =>
        put<T.Business>(`/v1/partner/business/${bid}/branches/${rid}`, body),
      banks: () => get<T.Bank[]>("/v1/partner/banks"),
      connectBank: (bid: string, bank_code: string, account_number: string) =>
        put<T.Business>(`/v1/partner/business/${bid}/bank`, { bank_code, account_number }),
      menu: (rid: string) => get<{ restaurant: T.Restaurant; categories: T.MenuCategory[]; items: T.MenuItem[]; option_groups: T.OptionGroup[] }>(
        `/v1/partner/restaurants/${rid}/menu`),
      setCategories: (rid: string, names: string[]) => put(`/v1/partner/restaurants/${rid}/categories`, { names }),
      createItem: (rid: string, item: Record<string, unknown>) => post<T.MenuItem>(`/v1/partner/restaurants/${rid}/items`, item),
      updateItem: (rid: string, id: string, item: Record<string, unknown>) => put<T.MenuItem>(`/v1/partner/restaurants/${rid}/items/${id}`, item),
      /** Sold out "today" comes back by itself in the morning; "changed" stays until somebody switches it on. */
      setAvailability: (rid: string, id: string, available: boolean, until?: "changed" | "today") =>
        patch<T.MenuItem>(`/v1/partner/restaurants/${rid}/items/${id}/availability`, { available, until }),
      setChoiceAvailability: (rid: string, groupId: string, choiceId: string, available: boolean, until?: "changed" | "today") =>
        patch<T.OptionGroup>(`/v1/partner/restaurants/${rid}/option-groups/${groupId}/choices/${choiceId}`, { available, until }),
      createOptionGroup: (rid: string, group: Omit<T.OptionGroup, "id" | "restaurant_id">) =>
        post<T.OptionGroup>(`/v1/partner/restaurants/${rid}/option-groups`, group),
      updateOptionGroup: (rid: string, id: string, group: Omit<T.OptionGroup, "id" | "restaurant_id">) =>
        put<T.OptionGroup>(`/v1/partner/restaurants/${rid}/option-groups/${id}`, group),
      /** How many are left; null: the shop does not count them. */
      setStock: (rid: string, id: string, left: number | null) =>
        put<T.MenuItem>(`/v1/partner/restaurants/${rid}/items/${id}/stock`, { left }),
      deleteItem: (rid: string, id: string) => del<void>(`/v1/partner/restaurants/${rid}/items/${id}`),
      /** A photo for a menu item: a data URL or base64 (JPEG, PNG or WebP, at most 5 MB). */
      setItemPhoto: (rid: string, id: string, data: string) => post<T.MenuItem>(`/v1/partner/restaurants/${rid}/items/${id}/photo`, { data }),
      removeItemPhoto: (rid: string, id: string) => del<T.MenuItem>(`/v1/partner/restaurants/${rid}/items/${id}/photo`),
      /** A whole menu or product list from a CSV file: a preview first, then `apply` to make the changes. */
      importMenu: (rid: string, csv: string, apply = false) =>
        post<T.MenuImportResult>(`/v1/partner/restaurants/${rid}/menu/import`, { csv, apply }),
      settings: (rid: string, body: Record<string, unknown>) => patch<T.Restaurant>(`/v1/partner/restaurants/${rid}/settings`, body),
      /** With `minutes` a pause ends by itself; without, it lasts until the shop opens again. */
      setAccepting: (rid: string, accepting: boolean, minutes?: 15 | 30 | 60 | 120) =>
        put<T.Restaurant>(`/v1/partner/restaurants/${rid}/accepting`, { accepting, minutes }),
      orders: (rid: string, status?: T.OrderStatus[]) => get<T.Order[]>(`/v1/partner/restaurants/${rid}/orders`, { status, limit: 100 }),
      accept: (rid: string, oid: string, prep_minutes: number) => post<T.Order>(`/v1/partner/restaurants/${rid}/orders/${oid}/accept`, { prep_minutes }),
      /** Also after accepting ("Can't fulfil"), until the rider has it. The items named as sold out are switched off on the menu. */
      reject: (rid: string, oid: string, reason: string, sold_out_item_ids?: string[]) =>
        post<T.Order>(`/v1/partner/restaurants/${rid}/orders/${oid}/reject`, { reason, sold_out_item_ids }),
      preparing: (rid: string, oid: string) => post<T.Order>(`/v1/partner/restaurants/${rid}/orders/${oid}/preparing`),
      /** 1 to 60 more minutes; the customer and the rider hear of the new time. `ready_by`: the order's, as it was on the
       * screen; when it is another one by now (pressed twice, or a colleague was faster) nothing more is added. */
      moreTime: (rid: string, oid: string, minutes: number, ready_by?: string | null) =>
        post<T.Order>(`/v1/partner/restaurants/${rid}/orders/${oid}/more-time`, { minutes, ready_by }),
      /** `checked_lines`: the lines ticked while packing, as positions in `order.lines`. */
      ready: (rid: string, oid: string, checked_lines?: number[]) =>
        post<T.Order>(`/v1/partner/restaurants/${rid}/orders/${oid}/ready`, { checked_lines }),
      handover: (rid: string, oid: string, code: string) => post<T.Order>(`/v1/partner/restaurants/${rid}/orders/${oid}/handover`, { code }),
      /** "Something is sold out". 422 `dearer_replacement` (`details.difference_kobo`): ask whether the shop gives it for the
       * same price, and send it again with `same_price`. */
      reportSoldOut: (rid: string, oid: string, report: T.SoldOutReport) =>
        post<T.Order>(`/v1/partner/restaurants/${rid}/orders/${oid}/changes`, report),
      /** "We have it after all", while the customer has not answered. */
      withdrawSoldOut: (rid: string, oid: string, changeId: string) =>
        del<T.Order>(`/v1/partner/restaurants/${rid}/orders/${oid}/changes/${changeId}`),
      complaints: (rid: string) => get<T.Complaint[]>(`/v1/partner/restaurants/${rid}/complaints`),
      /** For our team; the customer does not see it. */
      replyToComplaint: (rid: string, ticketId: string, text: string) =>
        post<T.Complaint>(`/v1/partner/restaurants/${rid}/complaints/${ticketId}/reply`, { text }),
      analytics: (rid: string, days = 14) => get<T.Analytics>(`/v1/partner/restaurants/${rid}/analytics`, { days }),
      settlements: (rid: string) => get<T.Settlement[]>(`/v1/partner/restaurants/${rid}/settlements`),
      location: (rid: string) => get<T.RestaurantLocation>(`/v1/partner/restaurants/${rid}/location`),
      updateLocation: (rid: string, body: T.RestaurantLocationUpdate) =>
        put<T.RestaurantLocation>(`/v1/partner/restaurants/${rid}/location`, body),
    },
    admin: {
      overview: () => get<T.Overview>("/v1/admin/overview"),
      analytics: (days = 14) => get<T.Analytics>("/v1/admin/analytics", { days }),
      /** The newest 200. `before`: `created_at` of the last row, for the next ones. `code`: only the order with this code (or
       * tracking number, or id), whatever its status; an empty list when there is none. */
      orders: (status?: T.OrderStatus, more: { before?: string; code?: string } = {}) =>
        get<T.Order[]>("/v1/admin/orders", { status, limit: 200, ...more }),
      order: (id: string) => get<T.AdminOrder>(`/v1/admin/orders/${id}`),
      /** A step from `moves`. `confirmation` where the move `needs_confirmation`: how the team knows that the customer has it. */
      transition: (id: string, body: {
        to: T.OrderStatus; reason: string; refund_amount_kobo?: number; liability?: string; confirmation?: T.DeliveryConfirmation;
        /** Which rule the refund follows, and for which things. */
        reason_code?: string; lines?: T.RefundLine[];
      }) => post<T.Order>(`/v1/admin/orders/${id}/transition`, body),
      /** What the rules give back for a reason and the ticked items; without a reason, for the one that fits best. */
      refundProposal: (id: string, reason_code?: string, lines: T.RefundLine[] = []) =>
        get<T.RefundProposal>(`/v1/admin/orders/${id}/refund-proposal`, {
          reason_code, lines: lines.map((l) => `${l.line}:${l.quantity}`).join(","),
        }),
      /** The rider's photo of what they handed over. */
      orderPhoto: (id: string) => file(`/v1/admin/orders/${id}/photo`),
      /** Leaves an order out of the shop's figures, or counts it again. */
      excludeFromScore: (id: string, excluded: boolean, reason?: string) =>
        put<{ order_id: string; not_counted: T.Order["not_counted"] }>(`/v1/admin/orders/${id}/score-exclusion`, { excluded, reason }),
      /** Also changes the rider of an order that is not collected yet. One who does not fit now is refused with
       * `rider_not_suitable` and `details.problems`; with `override` they get it all the same. A rider who is not active
       * (not checked yet, or suspended), or whose own order it is, never does. */
      assignRider: (id: string, rider_uid: string, reason?: string, override?: boolean) =>
        post<T.Order>(`/v1/admin/orders/${id}/assign-rider`, { rider_uid, reason, override }),
      /** Takes the rider off an order they have not collected; another one is looked for at once. */
      unassignRider: (id: string, reason: string) => post<T.Order>(`/v1/admin/orders/${id}/unassign-rider`, { reason }),
      applications: (status?: string) => get<T.Application[]>("/v1/admin/applications", { status }),
      decideApplication: (id: string, approve: boolean, reason?: string) => post<T.Application>(`/v1/admin/applications/${id}/decision`, { approve, reason }),
      /** Riders' KYC, checked by hand by the team (ADR-0039). */
      riderKyc: (status?: string) => get<T.RiderKycSummary[]>("/v1/admin/rider-kyc", { status }),
      riderKycDetail: (uid: string) => get<T.RiderKycReview>(`/v1/admin/rider-kyc/${uid}`),
      riderKycDocument: (uid: string, kind: string) => file(`/v1/admin/rider-kyc/${uid}/documents/${kind}`),
      /** Without approval the note is required: it tells the rider what to change. */
      decideRiderKyc: (uid: string, body: { approve: boolean; note?: string }) =>
        post<T.RiderKycReview>(`/v1/admin/rider-kyc/${uid}/decision`, body),
      restaurants: () => get<T.Restaurant[]>("/v1/admin/restaurants"),
      /** The commission agreed with one shop, in all its branches; null: the one in the price settings. */
      setCommission: (id: string, commission_bps: number | null, reason: string) =>
        put<void>(`/v1/admin/restaurants/${id}/commission`, { commission_bps, reason }),
      /** Without `days` over as many as the score is worked out from (the settings say how many). */
      restaurantRecord: (id: string, days?: number) => get<T.ShopRecord>(`/v1/admin/restaurants/${id}/record`, { days }),
      businesses: () => get<T.Business[]>("/v1/admin/businesses"),
      setRestaurantStatus: (id: string, status: string, reason: string) => put(`/v1/admin/restaurants/${id}/status`, { status, reason }),
      riders: () => get<T.RiderProfile[]>("/v1/admin/riders"),
      riderRecord: (uid: string, days = 30) => get<T.AdminRiderRecord>(`/v1/admin/riders/${uid}/record`, { days }),
      /** By phone number, email address, order code or name. */
      searchCustomers: (q: string) => post<T.CustomerRow[]>("/v1/admin/customers/search", { q }),
      customer: (uid: string) => get<T.CustomerPage>(`/v1/admin/customers/${uid}`),
      blockCustomer: (uid: string, blocked: boolean, reason?: string) =>
        put<T.CustomerPage>(`/v1/admin/customers/${uid}/blocked`, { blocked, reason }),
      team: () => get<T.TeamMember[]>("/v1/admin/team"),
      /** Somebody with an account, to give them a role. */
      findTeamMember: (email: string) => post<T.TeamMember>("/v1/admin/team/find", { email }),
      setTeamRoles: (uid: string, roles: T.StaffRole[]) => put<T.TeamMember>(`/v1/admin/team/${uid}`, { roles }),
      /** Who can open a shop on the shops' website. */
      shopPeople: (id: string) => get<T.ShopPerson[]>(`/v1/admin/restaurants/${id}/people`),
      /** Null: they don't work there any more. */
      setShopRole: (id: string, uid: string, role: T.ShopRole | null) => put<T.ShopPerson>(`/v1/admin/restaurants/${id}/people/${uid}`, { role }),
      liveRiders: () => get<T.LiveRider[]>("/v1/admin/riders/live"),
      mapsStatus: () => get<T.MapsStatus>("/v1/admin/maps/status"),
      setRiderStatus: (uid: string, status: string, reason: string) => put(`/v1/admin/riders/${uid}/status`, { status, reason }),
      refunds: (status?: string) => get<T.Refund[]>("/v1/admin/refunds", { status }),
      /** `provider_refund_id`: it was made on the payment provider's own pages already, under this number, so nothing is sent.
       * 422 with `details.field` "provider_refund_id" when the provider does not say the same. */
      decideRefund: (id: string, approve: boolean, note?: string, provider_refund_id?: string) =>
        post<T.Refund>(`/v1/admin/refunds/${id}/decision`, { approve, note, provider_refund_id }),
      /** Send a refund that failed at the payment provider again. */
      retryRefund: (id: string) => post<T.Refund>(`/v1/admin/refunds/${id}/retry`),
      /** How a refund turned out. The provider is asked and its answer counts: the row says how it is. 409 `still_running`
       * when nothing can be said yet; 422 with `details.field` "provider_refund_id" when its number there is needed. One
       * that failed can only be called made, with its number. */
      refundOutcome: (id: string, made: boolean, note: string, provider_refund_id?: string) =>
        post<T.Refund>(`/v1/admin/refunds/${id}/outcome`, { made, note, provider_refund_id }),
      /** The customer's account for a refund that needs it, given to our team: the same two steps as their own form. */
      refundBankDetails: (id: string, body: T.BankDetails) =>
        post<T.BankDetailsAnswer<T.Refund>>(`/v1/admin/refunds/${id}/bank-details`, body),
      payments: (status?: string) => get<T.PaymentView[]>("/v1/admin/payments", { status }),
      /** A payment that did not fit: taken as paid when it is exactly right after all, or what arrived is given back. */
      resolvePayment: (id: string, action: "accept" | "refund", note: string) =>
        post<T.PaymentView>(`/v1/admin/payments/${id}/resolve`, { action, note }),
      /** Asks for the money of a Yummy Chops Plus period to go back: all that is left of the payment, or a part. Somebody else
       * agrees to it, as to every refund. */
      askPaymentBack: (id: string, reason: string, amount_kobo?: number) =>
        post<T.Refund>(`/v1/admin/payments/${id}/refund`, { reason, amount_kobo }),
      /** The daily comparisons with the payment provider's own lists. */
      checks: () => get<T.MoneyCheck[]>("/v1/admin/checks"),
      /** `day` as 2026-12-24. */
      runCheck: (day: string) => post<T.MoneyCheck>("/v1/admin/checks", { day }),
      moneyReport: (from: string, to: string) => get<T.MoneyReport>("/v1/admin/reports/money", { from, to }),
      /** Every booking of a period as a CSV file, at most 366 days. */
      bookingsFile: (from: string, to: string) =>
        file(`/v1/admin/reports/transactions.csv?${new URLSearchParams({ from, to }).toString()}`),
      ledger: () => get<T.LedgerOverview>("/v1/admin/ledger"),
      settlements: () => get<T.Settlement[]>("/v1/admin/settlements"),
      /** Each shop's statement starts where its last one ended. */
      generateSettlements: (period_end: string) => post<unknown[]>("/v1/admin/settlements/generate", { period_end }),
      markSettlementPaid: (id: string, bank_reference: string, amount_kobo?: number) =>
        post(`/v1/admin/settlements/${id}/paid`, { bank_reference, amount_kobo }),
      /** The bank sent the money back: the shop is owed it again. `bank_reference`: of the transfer that is meant (409 when
       * another one has been sent since). */
      settlementCameBack: (id: string, note: string, bank_reference: string | null) =>
        post(`/v1/admin/settlements/${id}/returned`, { note, bank_reference }),
      payouts: (status?: string) => get<T.RiderPayout[]>("/v1/admin/payouts", { status }),
      decidePayout: (id: string, approve: boolean, bank_reference?: string) => post(`/v1/admin/payouts/${id}/decision`, { approve, bank_reference }),
      payoutCameBack: (id: string, note: string) => post(`/v1/admin/payouts/${id}/returned`, { note }),
      hubs: () => get<T.WaybillHub[]>("/v1/admin/hubs"),
      hubBoard: (hubId: string) => get<T.HubBoard>(`/v1/admin/hubs/${hubId}/board`),
      receiveWaybill: (hub_id: string, tracking_code: string) => post<T.HubItem>("/v1/admin/waybills/receive", { hub_id, tracking_code }),
      departWaybills: (hub_id: string, tracking_codes: string[], trip_reference: string) =>
        post<{ departed: string[]; skipped: { tracking_code: string; reason: string }[] }>("/v1/admin/waybills/depart", { hub_id, tracking_codes, trip_reference }),
      arriveWaybill: (hub_id: string, tracking_code: string) => post<T.HubItem>("/v1/admin/waybills/arrive", { hub_id, tracking_code }),
      collectWaybill: (hub_id: string, tracking_code: string, code: string) =>
        post<T.HubItem>("/v1/admin/waybills/collect", { hub_id, tracking_code, code }),
      /** What the transport companies are owed for the waybills they carried. */
      carrierBalances: () => get<T.CarrierBalances>("/v1/admin/carriers/balances"),
      carrierPayout: (carrierId: string, amount_kobo: number, bank_reference: string, key: string) =>
        post<{ transaction_id: string; recorded: boolean; owed_kobo: number }>(`/v1/admin/carriers/${carrierId}/payouts`, { amount_kobo, bank_reference }, key),
      growth: () => get<T.GrowthStats>("/v1/admin/growth"),
      growthConfig: () => get<T.GrowthConfig>("/v1/admin/config/growth"),
      saveGrowthConfig: (cfg: T.GrowthConfig) => put<T.GrowthConfig>("/v1/admin/config/growth", cfg),
      promoCodes: () => get<T.PromoCode[]>("/v1/admin/vouchers"),
      /** The shops a code can be for: a marketing manager may not open the list of restaurants itself. */
      promoCodeShops: () => get<{ id: string; name: string; area: string }[]>("/v1/admin/vouchers/shops"),
      savePromoCode: (code: string, body: Omit<T.PromoCode, "code" | "used_count">) =>
        put<T.PromoCode>(`/v1/admin/vouchers/${encodeURIComponent(code)}`, body),
      pricing: () => get<T.PricingConfig>("/v1/admin/config/pricing"),
      updatePricing: (cfg: T.PricingConfig) => put<T.PricingConfig>("/v1/admin/config/pricing", cfg),
      /** How long shops may take to answer, when riders are called, when an alert opens. */
      operationsConfig: () => get<T.OperationsConfig>("/v1/admin/config/operations"),
      /** The whole document; `defaults` is only for reading. `version_conflict` when somebody else saved it in between. */
      saveOperationsConfig: ({ defaults: _defaults, ...cfg }: T.OperationsConfig) =>
        put<T.OperationsConfig>("/v1/admin/config/operations", cfg),
      flags: () => get<Record<string, { key: string; name: string; enabled: boolean; description: string }>>("/v1/admin/flags"),
      setFlag: (key: string, enabled: boolean) => put(`/v1/admin/flags/${key}`, { enabled }),
      /** Who did what, the newest first: 100 of them, or `limit` (at most 500). `since` and `until` (not included) are moments: records of a time long ago. */
      audit: (q: { resource_type?: string; resource_id?: string; actor_id?: string; since?: string; until?: string; limit?: number } = {}) =>
        get<T.AuditEvent[]>("/v1/admin/audit", q),
      /** `active`: every request the team still has to do something about. `rider_id`: what a rider asked, and
       * the requests about orders that they carried. `before`: `created_at` of the last row. */
      tickets: (q?: string | {
        status?: string; category?: string; restaurant_id?: string; rider_id?: string; assigned_to?: string; overdue?: boolean; q?: string; before?: string;
      }) => get<T.SupportTicket[]>("/v1/admin/support/tickets", typeof q === "string" ? { status: q } : q),
      ticket: (id: string) => get<T.SupportTicket>(`/v1/admin/support/tickets/${id}`),
      /** Whom a request can be passed on to. */
      supportPeople: () => get<{ uid: string; name: string }[]>("/v1/admin/support/people"),
      supportStats: (days = 30) => get<T.SupportStats>("/v1/admin/support/stats", { days }),
      /** Riders' emergency alerts that are still open. */
      emergencies: () => get<T.Emergency[]>("/v1/admin/emergencies"),
      /** What the order watch and the team have found that needs a person now, the most urgent first. */
      alerts: () => get<T.AlertList>("/v1/admin/alerts"),
      /** "I'm on it" (in_progress), "Solved" (resolved), or only a note. */
      updateAlert: (id: string, body: { status?: "in_progress" | "resolved"; note?: string }) =>
        post<T.WatchAlert>(`/v1/admin/alerts/${id}`, body),
      /** An alert opened by a person, for what the watch cannot see. */
      openIncident: (body: { title: string; description: string; priority: T.AlertPriority; order_id?: string }) =>
        post<T.WatchAlert>("/v1/admin/incidents", body),
      /** What is left out stays. `resolution` is an answer, sent to the person; `note` is only for us; `assigned_to` is "me", a
       * uid, or null for nobody. */
      resolveTicket: (id: string, body: {
        status?: string; resolution?: string; note?: string; assigned_to?: string | null; priority?: T.SupportTicket["priority"];
        reason_code?: string; lines?: T.RefundLine[]; refund_amount_kobo?: number; refund_liability?: string;
      } | Record<string, unknown>) => patch<T.SupportTicket>(`/v1/admin/support/tickets/${id}`, body),
    },
  };
}

export type GudMealApi = ReturnType<typeof createApi>;

export function createAgentsApi(opts: ClientOptions) {
  const api = createApi(opts);
  return {
    chat: (body: { message: string; thread_id?: string | null; channel?: string; delivery_address?: unknown }) =>
      api.request<T.ChatResponse>("POST", "/v1/chat", { body }),
    approve: (threadId: string, approved: boolean, tool_call_id?: string) =>
      api.request<T.ChatResponse>("POST", `/v1/chat/${threadId}/approval`, { body: { approved, tool_call_id } }),
    threads: () => api.request<{ thread_id: string; title: string | null; updated_at: string }[]>("GET", "/v1/threads"),
    messages: (threadId: string) => api.request<{ role: "user" | "assistant"; text: string }[]>("GET", `/v1/threads/${threadId}/messages`),
    /** Every conversation of the signed-in person with Yummy (used when they delete their account). */
    deleteAllThreads: () => api.request<void>("DELETE", "/v1/threads"),
    metrics: (days = 7) => api.request<Record<string, unknown>>("GET", "/v1/admin/metrics", { query: { days } }),
    invocations: () => api.request<Record<string, unknown>[]>("GET", "/v1/admin/tool-invocations"),
  };
}
