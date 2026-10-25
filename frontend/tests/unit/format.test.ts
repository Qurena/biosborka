import { describe, expect, it } from "vitest";
import {
  dayLabel,
  errorText,
  partitionNews,
  remainingHours,
  safeUrl,
  summaryNews,
} from "../../src/lib/format";
import type { IssueResponse } from "../../src/api/types";
import fixture from "../../src/api/mock/fixtures/issue.ready.U_57706.4of5.json";

describe("public delivery presentation", () => {
  it("explains missing server configuration without exposing credentials", () => {
    const message = errorText({ code: "LLM_NOT_CONFIGURED" });
    expect(message).toContain("не настроен");
    expect(message).not.toContain("API_KEY");
  });
  it.each([
    "javascript:alert(1)",
    "data:text/html,x",
    "//evil.test",
    "https://u:p@example.test",
    "file:///tmp/a",
  ])("rejects unsafe URL %s", (value) => expect(safeUrl(value)).toBeNull());
  it("keeps a safe source URL", () =>
    expect(safeUrl("https://example.test/news/1")).toBe(
      "https://example.test/news/1",
    ));
  it("uses Moscow dates independently of browser timezone", () =>
    expect(dayLabel("2026-10-23T22:15:00Z")).toBe("24 октября"));
  it("does not show negative TTL", () =>
    expect(remainingHours("2026-10-23T20:00:00Z", "2026-10-24T00:00:00Z")).toBe(
      0,
    ));
  it("uses first supported item as primary without changing its original rank", () => {
    const issue = structuredClone(fixture) as IssueResponse;
    issue.delivery!.items[0].analysis = null;
    const parts = partitionNews(issue);
    expect(parts.primary?.rank).toBe(2);
    expect(parts.sources.map((i) => i.rank)).toEqual([1, 5]);
  });
  it("hides saved items and leaves analysis null", () => {
    const issue = structuredClone(fixture) as IssueResponse;
    issue.user_state[issue.delivery!.items[0].news_id] = {
      pinned: false,
      hidden: true,
      feedback: null,
    };
    const result = partitionNews(issue);
    expect(result.analyzed).toHaveLength(3);
    expect(result.hidden).toHaveLength(1);
    expect(result.sources[0].analysis).toBeNull();
  });
  it("deduplicates saved issues by date then original rank", () => {
    const current = structuredClone(fixture) as IssueResponse;
    const old = structuredClone(current);
    old.issue.issue_date = "2026-10-23";
    old.delivery!.items.reverse();
    const result = summaryNews([old, current]);
    expect(result).toHaveLength(5);
    expect(result.every((row) => row.date === "2026-10-24")).toBe(true);
    expect(result.map((row) => row.item.rank)).toEqual([1, 2, 3, 4, 5]);
  });
});
