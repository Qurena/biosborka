import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Analysis } from "../../src/components/Analysis";
import type { DeliveryItem } from "../../src/api/types";
describe("untrusted public strings", () => {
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
