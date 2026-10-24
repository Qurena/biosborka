import { useMemo } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./api";
import type {
  CompanyAccess,
  IssueResponse,
  NewsUserState,
  Me,
} from "./api/types";
import { useSession } from "./Session";
import { errorText } from "./lib/format";
import { useToast } from "./components/Shared";

export function useScope(company: CompanyAccess) {
  const me = useSession();
  const userId = me.user.user_id;
  const companyId = company.company_id;
  const role = company.recipient_role;
  return useMemo(
    () => ["digest", userId, companyId, role] as const,
    [userId, companyId, role],
  );
}
export function useIssue(company: CompanyAccess, issueId?: string) {
  const prefix = useScope(company);
  const me = useSession();
  const client = useQueryClient();
  const key = useMemo(
    () => crypto.randomUUID(),
    [company.company_id, me.today],
  );
  const queryKey = [...prefix, "issue", issueId || `today:${me.today}`];
  return useQuery({
    queryKey,
    queryFn: ({ signal }) => {
      const saved = client.getQueryData<IssueResponse>(queryKey);
      const id = issueId || saved?.issue.issue_id;
      return id
        ? api.issue(id, signal)
        : api.ensureIssue(company.company_id, key, signal);
    },
    retry: false,
    refetchOnWindowFocus: true,
    refetchInterval: (query) =>
      !query.state.error &&
      ["queued", "running"].includes(query.state.data?.issue.job.status || "")
        ? 1000
        : false,
  });
}
export function useNewsState(company: CompanyAccess, newsId: string) {
  const client = useQueryClient();
  const scope = useScope(company);
  const toast = useToast();
  const current = () =>
    client.getQueryData<Me>(["session"])?.user.user_id === scope[1];
  return useMutation({
    mutationFn: (patch: Partial<NewsUserState>) =>
      api.newsState(company.company_id, newsId, patch),
    scope: { id: [...scope, newsId].join(":") },
    onMutate: async (patch) => {
      await client.cancelQueries({ queryKey: [...scope, "issue"] });
      const previous = client.getQueriesData<IssueResponse>({
        queryKey: [...scope, "issue"],
      });
      client.setQueriesData<IssueResponse>(
        { queryKey: [...scope, "issue"] },
        (value) =>
          value
            ? {
                ...value,
                user_state: {
                  ...value.user_state,
                  [newsId]: {
                    ...(value.user_state[newsId] || {
                      pinned: false,
                      hidden: false,
                      feedback: null,
                    }),
                    ...patch,
                  },
                },
              }
            : value,
      );
      return previous;
    },
    onError: (error, _patch, previous) => {
      if (!current()) return;
      previous?.forEach(([key, value]) => client.setQueryData(key, value));
      toast(errorText(error));
    },
    onSettled: () =>
      current()
        ? client.invalidateQueries({ queryKey: [...scope, "issue"] })
        : undefined,
  });
}
