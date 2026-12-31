import { formatWhen, type SupportTicket } from "@gudmeal/api-client";
import { Badge } from "@gudmeal/ui";
import { TriangleAlert } from "lucide-react";
import { overdueSince } from "@/lib/tickets";

/** "Overdue since 2:20 PM", on a request that we have not answered or solved in time. */
export function Overdue({ ticket }: { ticket: SupportTicket }) {
  if (!ticket.overdue) return null;
  const since = overdueSince(ticket);
  return <Badge tone="danger"><TriangleAlert className="size-3" aria-hidden="true" /> Overdue{since && ` since ${formatWhen(since)}`}</Badge>;
}
