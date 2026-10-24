import Ajv from "ajv";
import addFormats from "ajv-formats";
import { describe, expect, it } from "vitest";
import deliverySchema from "../../../docs/contracts/ml-delivery-v1.schema.json";
import followupSchema from "../../../docs/contracts/ml-followup-v1.schema.json";
import type { IssueResponse } from "../../src/api/types";

const ajv = new Ajv({ strict: false });
addFormats(ajv);
const delivery = ajv.compile(deliverySchema);
const followup = ajv.compile(followupSchema);
const files = import.meta.glob("../../src/api/mock/fixtures/*.json", {
  eager: true,
  import: "default",
}) as Record<string, Record<string, unknown>>;
const uuid =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
describe("adapted synthetic fixtures", () => {
  for (const [name, value] of Object.entries(files)) {
    if (value.issue)
      it(name.split("/").pop()!, () => {
        const issue = value as unknown as IssueResponse;
        expect(issue.issue.issue_id).toMatch(uuid);
        expect(issue.issue.job.job_id).toMatch(uuid);
        if (issue.issue.chat) expect(issue.issue.chat.chat_id).toMatch(uuid);
        if (issue.delivery) {
          expect(
            delivery(issue.delivery),
            JSON.stringify(delivery.errors),
          ).toBe(true);
          expect(issue.delivery.company_id).toBe(issue.issue.company_id);
          expect(issue.delivery.recipient_role).toBe(
            issue.issue.recipient_role,
          );
          expect(issue.delivery.status).toBe(issue.issue.delivery_status);
          expect(issue.delivery.ai_generated).toBe(
            issue.delivery.items.some((item) => item.analysis !== null),
          );
          expect(
            new Set(issue.delivery.items.map((item) => item.news_id)).size,
          ).toBe(issue.delivery.items.length);
        }
      });
    const messages = value.messages as
      | { followup?: unknown; message_id: string }[]
      | undefined;
    if (messages)
      it(`${name} message UUID and followup schema`, () => {
        for (const message of messages) {
          expect(message.message_id).toMatch(uuid);
          if (message.followup)
            expect(
              followup(message.followup),
              JSON.stringify(followup.errors),
            ).toBe(true);
        }
      });
  }
});
