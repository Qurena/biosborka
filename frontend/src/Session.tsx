import { createContext, useContext } from "react";
import { useQuery } from "@tanstack/react-query";
import type { Me } from "./api/types";
import { api } from "./api";

export const SessionContext = createContext<Me | null>(null);
export function useSession() {
  const me = useContext(SessionContext);
  if (!me) throw new Error("Session is required");
  return me;
}
export function useMe() {
  return useQuery({
    queryKey: ["session"],
    queryFn: ({ signal }) => api.me(signal),
    retry: false,
    staleTime: 30_000,
    refetchInterval: 60_000,
    refetchOnWindowFocus: true,
  });
}
