import { useQuery } from "@tanstack/react-query";
import { useApi } from "./api";
import { KEEPS_ASKING } from "./asking";

/** Who is signed in and what their role allows. Asked again until it is known: before that nothing rings. */
export function useMe() {
  const api = useApi();
  return useQuery({
    queryKey: ["me"], queryFn: () => api.me.get(), refetchInterval: (query) => (query.state.data ? false : 10_000), ...KEEPS_ASKING,
  });
}

/** Whether the role of the signed-in person allows something (`ROLE_PERMISSIONS` in the API's security/rbac.py); nothing
 * until that is known. */
export function useCan(): (permission: string) => boolean {
  const me = useMe();
  return (permission) => !!me.data?.permissions.includes(permission);
}
