import { safe, serverApi } from "@/lib/server-api";

/** How the fees work, with the rates of the settings as they are now, for the help centre and the terms. Null when the
 * settings can't be read: the texts then name no amount, never an old one. */
export async function currentFees(): Promise<string | null> {
  const { data } = await safe(serverApi.catalog.publicConfig());
  const fees = data?.fees_text;
  return typeof fees === "string" && fees ? fees : null;
}
