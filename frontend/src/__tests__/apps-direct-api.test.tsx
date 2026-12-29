import { expect, it } from "vitest";

import { APPLICATIONS } from "@/lib/applications";

it("offers both a tool (Codex) and direct API / SDK use", () => {
  const ids = APPLICATIONS.map((a) => a.id);
  expect(ids).toContain("codex");
  expect(ids).toContain("api");
});
