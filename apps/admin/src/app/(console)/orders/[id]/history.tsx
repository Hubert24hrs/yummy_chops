import { formatDateTime, formatNaira, formatWhen, type OrderEvent, type OrderNotice } from "@gudmeal/api-client";
import { Badge, Card, StatusBadge } from "@gudmeal/ui";

const WHO: Record<string, string> = { customer: "the customer", restaurant: "the shop", rider: "the rider", staff: "our team", system: "the system" };
const REPORTED: Record<string, string> = {
  shop_not_ready: "the shop is not ready", shop_closed: "the shop is closed", customer_unreachable: "the customer can't be reached",
  wrong_address: "the address can't be found", customer_refused: "the customer refuses it", other: "something else",
};
const CONFIRMED: Record<string, string> = {
  code: "Confirmed with the customer's code", called_customer: "We called the customer", customer_message: "The customer wrote to us", photo: "There is a photo",
};
/** The ways a notice can take besides the app and the website (ADR-0044), as the server names them. */
const WAY: Record<string, string> = { email: "e-mail", sms: "text message", whatsapp: "WhatsApp" };
type Facts = Record<string, unknown>;
const text = (value: unknown) => (typeof value === "string" ? value : "");

/** Something that happened without a new status, in the team's words. `said`: what the customer reads about it, for a note
 * that this page has no words for. */
function noteWords(note: string, facts: Facts, said: OrderEvent["text"]): string {
  const rider = text(facts.rider_name) || "The rider";
  const gone = text(facts.gone);
  const instead = text(facts.instead);
  const back = typeof facts.refund_kobo === "number" && facts.refund_kobo > 0 ? `. ${formatNaira(facts.refund_kobo)} goes back` : "";
  const words: Record<string, string> = {
    arrived_at_shop: `${rider} is at the pickup${facts.noticed ? " (seen by their position)" : ""}`,
    arrived_at_door: `${rider} is at the customer's door`,
    more_time: `The shop needs ${facts.minutes} more minutes`,
    late_told: `The customer was told that it arrives at about ${formatWhen(text(facts.arrives_at))}`,
    looking_for_rider_told: "The customer was told that we are still looking for a rider",
    cancel_offered: "The customer may cancel now and get everything back: no rider was found",
    ready: "The shop marked it ready",
    instructions_changed: "The customer changed the delivery instructions",
    problem_reported: `${rider} reported a problem: ${REPORTED[text(facts.kind)] ?? "something else"}`,
    charged_back: `The customer's bank took ${typeof facts.amount_kobo === "number" ? formatNaira(facts.amount_kobo) : "the money"} back`,
    ...(gone && {
      sold_out: `${gone} is sold out${instead ? `. The shop offers ${instead} instead` : ""}`,
      sold_out_found: `The shop has ${gone} after all`,
      sold_out_replaced: `${instead} comes instead of ${gone}${back}`,
      sold_out_removed: `${gone} is off the order${back}`,
    }),
  };
  return words[note] ?? said ?? note.replaceAll("_", " ");
}

/** What was kept with a new status, as far as it says more than the status itself. */
function stepWords({ from_status, to_status, metadata: facts = {} }: OrderEvent): string[] {
  const rider = text(facts.rider_name);
  const confirmed = (facts.confirmation ?? {}) as Facts;
  const soldOut = Array.isArray(facts.sold_out_item_ids) ? facts.sold_out_item_ids.length : 0;
  return [
    to_status === "restaurant_accepted" && facts.prep_minutes ? `ready in ${facts.prep_minutes} minutes` : "",
    to_status === "rider_assigned" && rider ? `${rider}${facts.manual ? ", chosen by our team" : ""}` : "",
    from_status === "rider_assigned" && facts.unassigned_rider ? `${rider || "The rider"} ${facts.by === "rider" ? "gave it back" : "was taken off"}` : "",
    confirmed.kind ? `${CONFIRMED[text(confirmed.kind)] ?? text(confirmed.kind)}${confirmed.note ? `: “${text(confirmed.note)}”` : ""}` : "",
    typeof facts.refund_amount_kobo === "number" ? `refund of ${formatNaira(facts.refund_amount_kobo)}` : "",
    soldOut ? `${soldOut === 1 ? "1 item" : `${soldOut} items`} sold out and switched off` : "",
  ].filter(Boolean);
}

export function Timeline({ events }: { events: OrderEvent[] }) {
  return (
    <Card className="p-5">
      <h2 className="mb-3 font-semibold">Timeline</h2>
      <ol className="space-y-2 text-sm">
        {events.map((e) => {
          const note = e.from_status === e.to_status ? text(e.metadata?.note) : "";
          const said = [...(note ? [] : stepWords(e)), ...(e.reason ? [`“${e.reason}”`] : [])];
          return (
            <li key={e.id} className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
              <span className="w-36 text-muted">{formatDateTime(e.at)}</span>
              {note ? <span>{noteWords(note, e.metadata ?? {}, e.text)}</span> : <StatusBadge status={e.to_status} />}
              <span className="text-muted">by {WHO[e.actor_type] ?? e.actor_type}{e.actor_id && e.actor_type !== "system" ? ` (${e.actor_id.slice(0, 10)})` : ""}</span>
              {said.map((words, i) => <span key={i} className="min-w-0 break-words">{words}</span>)}
            </li>
          );
        })}
      </ol>
    </Card>
  );
}

export function ToldCustomer({ notices }: { notices: OrderNotice[] }) {
  return (
    <Card className="p-5">
      <h2 className="mb-3 font-semibold">What the customer was told</h2>
      {notices.length === 0 ? <p className="text-sm text-muted">Nothing yet.</p> : (
        <ul className="space-y-3 text-sm">
          {notices.map((n) => {
            const ways = Object.entries(n.sent ?? {}).sort(([, a], [, b]) => Date.parse(a) - Date.parse(b));
            return (
              <li key={n.id}>
                <p className="flex flex-wrap items-center gap-2">
                  <span className="text-muted">{formatWhen(n.created_at)}</span> <strong className="min-w-0 break-words">{n.title}</strong>
                  {n.read_at ? <Badge tone="success">Read</Badge> : <Badge>{n.queued_at ? "Not read yet" : "Not sent yet"}</Badge>}
                </p>
                <p className="break-words">{n.body}</p>
                {ways.length > 0 && <p className="text-muted">Also by {ways.map(([way, at]) => `${WAY[way] ?? way} ${formatWhen(at)}`).join(" · ")}</p>}
              </li>
            );
          })}
        </ul>
      )}
    </Card>
  );
}
