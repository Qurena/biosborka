import { useSyncExternalStore } from "react";
import { useQueryClient } from "@tanstack/react-query";
import type { CompanyAccess, FeedbackValue, IssueResponse } from "../api/types";
import { useScope } from "../hooks";

export const negativeFeedback: Exclude<FeedbackValue, "Полезно">[] = [
  "Не про мой бизнес",
  "Неточный разбор",
  "Уже знал(а)",
];

// The API has no standalone GET for news state. Reuse its issue responses and
// observe query-cache updates, including optimistic rollback and refetch.
export function useKnownFeedback(company: CompanyAccess, newsId: string) {
  const client = useQueryClient();
  const scope = useScope(company);
  const read = () => {
    const issues = client.getQueriesData<IssueResponse>({
      queryKey: [...scope, "issue"],
    });
    for (const [, issue] of issues) {
      const state = issue?.user_state[newsId];
      if (state) return state.feedback;
    }
    return undefined;
  };
  return useSyncExternalStore(
    (callback) => client.getQueryCache().subscribe(callback),
    read,
    read,
  );
}
