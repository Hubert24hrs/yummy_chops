"use client";

import { Bell } from "lucide-react";
import Link from "next/link";
import { useUnreadNotices } from "@/lib/notices";

/** The way to the notices, with a dot while something is new. */
export function NoticeBell() {
  const unread = useUnreadNotices();
  return (
    <Link href="/notices" aria-label={unread > 0 ? `Notices, ${unread} new` : "Notices"}
      className="relative grid size-11 shrink-0 place-items-center rounded-full hover:bg-surface-muted">
      <Bell className="size-5" aria-hidden="true" />
      {unread > 0 && <span className="absolute right-2.5 top-2.5 size-2.5 rounded-full bg-primary ring-2 ring-background" aria-hidden="true" />}
    </Link>
  );
}
