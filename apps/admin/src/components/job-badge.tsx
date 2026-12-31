import { Badge } from "@gudmeal/ui";

const ANSWER: Record<string, string> = {
  offered: "Asked, no answer yet", accepted: "Took it", declined: "Said no", expired: "Did not answer", cancelled: "Not needed any more", completed: "Delivered it",
};
const ENDED: Record<string, string> = {
  rider: "Gave it back", staff: "Taken off by our team", watch: "Taken off: they did not come", system: "Not needed any more",
};

/** What became of a job that a rider was asked to do or given. `by`: who took it from them. `unseen`: it ran out while their app
 * was closed, so it is not one that they missed. */
export function JobBadge({ status, by, unseen }: { status: string; by: string | null; unseen?: boolean }) {
  return (
    <Badge tone={["accepted", "completed"].includes(status) ? "success" : "neutral"}>
      {status === "expired" && unseen ? "Their app was closed" : (status === "cancelled" && by && ENDED[by]) || ANSWER[status] || status}
    </Badge>
  );
}
