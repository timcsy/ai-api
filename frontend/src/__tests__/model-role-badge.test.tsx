import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ModelRoleBadge, ModelRoleHint } from "@/components/model-role-badge";

function renderBadges(body: unknown, status = 200) {
  const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(
    async () =>
      new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }),
  );
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = render(
    <QueryClientProvider client={qc}>
      <ModelRoleBadge slug="azure/day" />
      <ModelRoleBadge slug="azure/pro" />
      <ModelRoleBadge slug="azure/unlisted" />
      <ModelRoleHint />
    </QueryClientProvider>,
  );
  return { ...view, fetchMock };
}

const MODELS = {
  "azure/day": { role: "everyday" },
  "azure/pro": { role: "advanced" },
};

describe("model roles", () => {
  it("shows role and honest guidance", async () => {
    renderBadges({ configured: true, install_default: "azure/day", models: MODELS });
    expect(await screen.findByText("主力")).toBeInTheDocument();
    expect(screen.getAllByText("進階")).toHaveLength(2); // unlisted counts as advanced
    expect(screen.getByText(/重要.*建議.*進階模型/)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/一樣好|同樣好|沒有差別/);
  });

  it.each([
    ["not configured", { configured: false, install_default: null, models: MODELS }, 200],
    ["request failed", { error: {} }, 500],
  ])("shows nothing when %s", async (_n, body, status) => {
    const { container, fetchMock } = renderBadges(body, status);
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 20));
    expect(container).toBeEmptyDOMElement();
  });
});
