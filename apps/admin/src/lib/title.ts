import { usePathname } from "next/navigation";
import { useEffect, useSyncExternalStore } from "react";

const SITE = "Yummy Chops Command Centre";

let own: string | null = null;
const readers = new Set<() => void>();
const listen = (reader: () => void) => { readers.add(reader); return () => { readers.delete(reader); }; };
const put = (name: string | null) => { own = name; readers.forEach((reader) => reader()); };

/** The name of a page about one thing, for the browser's tab: "Order AB12CD". The others have the one from the menu. The name of
 * a customer does not go in: the browser remembers the titles of all pages. */
export function usePageName(name: string | null | undefined) {
  useEffect(() => {
    if (!name) return;
    put(name);
    return () => put(null);
  }, [name]);
}

/** Writes the title of the tab: what rings, then the page. It has to be one place: two would write over each other. */
export function useTabTitle(alarm: string | null, page: string | null) {
  const path = usePathname();
  const name = useSyncExternalStore(listen, () => own, () => null) ?? page;
  useEffect(() => {
    if (!alarm && !name) return;
    const before = document.title;
    const title = [alarm, name ?? before, name && SITE].filter(Boolean).join(" · ");
    const write = () => { if (document.title !== title) document.title = title; };
    write();
    // Next.js puts its own title there with every page, sometimes a moment after the page itself.
    const watch = new MutationObserver(write);
    watch.observe(document.head, { childList: true });
    return () => { watch.disconnect(); document.title = before; };
  }, [alarm, name, path]);
}
