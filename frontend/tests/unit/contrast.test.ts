import { expect, it } from "vitest";
function luminance(color: string) {
  const rgb = color
    .match(/[a-f0-9]{2}/gi)!
    .map((x) => parseInt(x, 16) / 255)
    .map((x) => (x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4));
  return rgb[0] * 0.2126 + rgb[1] * 0.7152 + rgb[2] * 0.0722;
}
const contrast = (a: string, b: string) => {
  const x = luminance(a),
    y = luminance(b);
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
};
it("small text uses accessible palette while primary brand red remains decorative", () => {
  expect(contrast("EF3124", "FFFFFF")).toBeLessThan(4.5);
  for (const [a, b] of [
    ["FFFFFF", "D41F14"],
    ["A3160B", "FEEDEB"],
    ["6B7077", "F3F4F6"],
    ["4A4E54", "FFFFFF"],
  ])
    expect(contrast(a, b), `${a}/${b}`).toBeGreaterThanOrEqual(4.5);
});
