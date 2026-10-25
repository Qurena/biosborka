import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { Analysis, Followup } from "../../src/components/Analysis";
import type { DeliveryItem, MlFollowupV1 } from "../../src/api/types";
afterEach(cleanup);
describe("untrusted public strings", () => {
  it("links the selected context without fabricating a model quote", () => {
    const items: DeliveryItem[] = ["one", "two"].map((news_id, index) => ({
      news_id,
      rank: index + 1,
      title: `Новость ${news_id}`,
      source: "Источник",
      url: `https://example.test/${news_id}`,
      published_at: "2026-10-24T09:00:00Z",
      analysis: null,
    }));
    const followup: MlFollowupV1 = {
      schema_version: "ml.followup.v1",
      company_id: "U_1",
      recipient_role: "CFO",
      status: "answered",
      answer: "Ответ <script>alert(1)</script>",
      citations: [],
      ai_generated: true,
      bank_position: null,
      bank_position_status: "unavailable",
      disclaimer: "Тест",
    };
    const { container } = render(
      <Followup followup={followup} items={items} selectedNewsId="two" />,
    );
    expect(screen.getByText("Источники контекста")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Новость two/ })).toHaveAttribute(
      "href",
      "https://example.test/two",
    );
    expect(screen.queryByRole("link", { name: /Новость one/ })).toBeNull();
    expect(container.querySelector("blockquote,script")).toBeNull();
    expect(screen.getByText(followup.answer)).toBeInTheDocument();
  });
  it("renders model output as text and blocks javascript sources", () => {
    const item: DeliveryItem = {
      news_id: "x",
      rank: 2,
      title: "<img src=x onerror=alert(1)>",
      source: "Тест",
      url: "javascript:alert(1)",
      published_at: "2026-10-24T09:00:00Z",
      analysis: {
        source_quote: "<script>alert(1)</script>",
        why_relevant: "<b>Текст</b>",
        risks: [],
        opportunities: [],
        checks: [],
      },
    };
    const { container } = render(<Analysis item={item} disclaimer="Тест" />);
    expect(screen.getByText("<b>Текст</b>")).toBeInTheDocument();
    expect(container.querySelector("script,img")).toBeNull();
    expect(container.querySelector("a")).toBeNull();
    expect(
      screen.getByRole("region", { name: "Аналитика Альфа-Банка" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Макет материала")).toBeInTheDocument();
  });
});
