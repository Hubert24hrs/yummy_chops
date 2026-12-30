// Shows the notices about orders, also while the site is closed. src/lib/browser-notices.ts starts it when somebody switches
// "Tell me on this computer when an order comes in" on, and takes it away again.

/** The page that a notice is about: the same as `noticePath` in src/lib/notices.ts (browser-notices.test.tsx compares them). */
function pageOf({ kind, restaurant_id, ticket_id, order_id, about }) {
  if (!restaurant_id) return "/";
  const shop = `/r/${restaurant_id}`;
  if (kind === "support") return `${shop}/help${ticket_id ? `/${ticket_id}` : ""}`;
  if (kind === "business") return `${shop}/business`;
  if (ticket_id) return `${shop}/complaints`;
  if (about === "menu") return `${shop}/menu`;
  return `${shop}/orders${order_id ? `?order=${order_id}` : ""}`;
}

/** In a tab that is open already: a new one for each notice would leave a dozen that all ring. */
async function show(page) {
  const tabs = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
  const tab = tabs.find(({ url }) => !url.endsWith("/login"));
  if (!tab) return self.clients.openWindow(page);
  await tab.focus();
  tab.postMessage({ page });
}

// A newer version of this file works at once, also when the site stays open for weeks.
self.addEventListener("install", () => self.skipWaiting());

self.addEventListener("push", (event) => {
  const { notification, data = {} } = event.data?.json() ?? {};
  if (!notification?.title) return;
  const { title, body, tag, renotify, requireInteraction } = notification;
  event.waitUntil(self.registration.showNotification(title, { body, tag, renotify: !!tag && !!renotify, requireInteraction, icon: "/icon.png", data }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  event.waitUntil(show(pageOf(event.notification.data ?? {})));
});
