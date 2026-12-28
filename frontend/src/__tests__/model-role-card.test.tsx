import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { ModelRoleCard } from "@/components/model-role-card";

it("saves the role, and only a 主力 model can be the install default", async () => {
  const sent: { url: string; body: unknown }[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    sent.push({ url: String(input), body: JSON.parse(String(init?.body)) });
    return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
  });
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ModelRoleCard slug="azure/day" role={null} isInstallDefault={false} />
    </QueryClientProvider>,
  );
  const def = screen.getByRole("checkbox", { name: /新安裝/ });
  expect(def).toBeDisabled();
  fireEvent.click(screen.getByRole("radio", { name: /主力/ }));
  fireEvent.click(def);
  fireEvent.click(screen.getByRole("button", { name: "儲存" }));
  await waitFor(() => expect(sent).toHaveLength(1));
  expect(sent[0]?.url).toContain("/admin/catalog/models/azure/day/role");
  expect(sent[0]?.body).toEqual({ role: "everyday", install_default: true });

  fireEvent.click(screen.getByRole("radio", { name: /^進階/ }));
  fireEvent.click(await screen.findByRole("button", { name: "儲存" }));
  await waitFor(() => expect(sent).toHaveLength(2));
  expect(sent[1]?.body).toEqual({ role: "advanced", install_default: false });
});
