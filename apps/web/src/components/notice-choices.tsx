"use client";

import type { CustomerProfile, NoticeChoices as Choices } from "@gudmeal/api-client";
import { Card, Toggle } from "@gudmeal/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Problem } from "@/components/order-parts";
import { publicApi, useApi } from "@/lib/api";
import { useAction } from "@/lib/order-actions";

/** Which news somebody wants besides what is in the app, and by which way. A way that the server can't send is not shown. */
export function NoticeChoices({ chosen }: { chosen: Choices }) {
  const api = useApi();
  const config = useQuery({ queryKey: ["public-config"], queryFn: () => publicApi.catalog.publicConfig() });
  const ways = config.data?.notices as Partial<Choices> | undefined;
  const whatsapp = useQuery({ queryKey: ["whatsapp"], queryFn: () => api.whatsapp.status(), enabled: Boolean(ways?.whatsapp) });
  return (
    <Card id="notices" className="scroll-mt-20 space-y-2 p-5 text-sm">
      <h2 className="text-base font-semibold">Notices</h2>
      <p className="text-muted">News about an order, your money or an answer from us always reaches you in the app.</p>
      <Choice of="rewards" label="Points and Plus on this phone" chosen={chosen} note="On a phone with our app, where you are signed in." />
      {ways?.email && <Choice of="email" label="E-mail" chosen={chosen} />}
      {ways?.sms && <Choice of="sms" label="Text messages (only for people without the app)" chosen={chosen} />}
      {ways?.whatsapp && (
        <Choice of="whatsapp" label="WhatsApp" chosen={chosen}
          note={whatsapp.data?.linked === false ? "No WhatsApp number is connected yet. Connect it under “Order on WhatsApp” on this page." : undefined} />
      )}
    </Card>
  );
}

function Choice({ of, label, chosen, note }: { of: keyof Choices; label: string; chosen: Choices; note?: string }) {
  const api = useApi();
  const qc = useQueryClient();
  const save = useAction<CustomerProfile, boolean>({
    mutationFn: (on) => api.me.updateProfile({ notices: { [of]: on } }),
    // Only this one: another switch may have been answered in between.
    onSuccess: (profile, on) => qc.setQueryData<CustomerProfile>(["profile"], (p) => (
      p?.notices ? { ...p, notices: { ...p.notices, [of]: profile.notices?.[of] ?? on } } : p
    )),
  });
  return (
    <div>
      <Toggle label={label} className="min-h-11" checked={save.isPending ? save.variables : chosen[of]} onChange={(on) => save.mutate(on)} />
      {note && <p className="text-xs text-muted">{note}</p>}
      <Problem error={save.error} />
    </div>
  );
}
