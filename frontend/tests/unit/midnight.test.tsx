import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { expect, it, vi } from "vitest";
import { useIssue } from "../../src/hooks";
import { SessionContext } from "../../src/Session";
import type { Me } from "../../src/api/types";
import meJson from "../../src/api/mock/fixtures/me.single-company.json";
import issue from "../../src/api/mock/fixtures/issue.ready.U_57706.4of5.json";
const prepare = vi.hoisted(() => vi.fn());
vi.mock("../../src/api", () => ({ api: { ensureIssue: prepare } }));
it("uses a fresh query and idempotency key on the next server day", async () => {
  const me = structuredClone(meJson) as Me;
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  prepare.mockResolvedValue(issue);
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>
      <SessionContext.Provider value={me}>{children}</SessionContext.Provider>
    </QueryClientProvider>
  );
  const { result, rerender, unmount } = renderHook(
    () => useIssue(me.companies[0]),
    { wrapper },
  );
  await waitFor(() => expect(result.current.isSuccess).toBe(true));
  const first = prepare.mock.calls[0][1];
  me.today = "2026-10-25";
  rerender();
  await waitFor(() => expect(prepare).toHaveBeenCalledTimes(2));
  expect(prepare.mock.calls[1][1]).not.toBe(first);
  unmount();
  client.clear();
});
