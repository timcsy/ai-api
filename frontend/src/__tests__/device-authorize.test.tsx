import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import { DeviceAuthorizePage } from "@/routes/device-authorize";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(status === 204 ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function renderPage(code: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/device?code=${code}`]}>
        <Routes>
          <Route path="/device" element={<DeviceAuthorizePage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("<DeviceAuthorizePage />", () => {
  it("shows the device request summary and the member's allocations to pick", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : (input as Request).url;
      if (url.includes("/me/device/ABCD-EFGH")) {
        return jsonResponse(200, {
          user_code: "ABCD-EFGH",
          device_label: "Codex on host-x",
          status: "pending",
          created_at: "2026-06-05T00:00:00Z",
          expires_at: "2026-06-05T00:10:00Z",
        });
      }
      if (url.endsWith("/me/allocations")) {
        return jsonResponse(200, [
          { id: "a1", resource_model: "gpt-4o-mini", display_name: "GPT-4o mini", status: "active" },
        ]);
      }
      return jsonResponse(404, { error: {} });
    });

    renderPage("ABCD-EFGH");

    await waitFor(() => expect(screen.getByText("Codex on host-x")).toBeInTheDocument());
    expect(screen.getByRole("button", { name: "授權這台裝置" })).toBeInTheDocument();
    expect(screen.getByText("這台裝置可用哪些模型（可多選）")).toBeInTheDocument();
  });

  it("surfaces an error for an unknown / expired code", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      jsonResponse(404, { error: { code: "not_found", message: "gone" } }),
    );
    renderPage("ZZZZ-ZZZZ");
    await waitFor(() =>
      expect(screen.getByText(/找不到或已過期的代碼/)).toBeInTheDocument(),
    );
  });

  it("ticks the default everyday model, shows roles, and lets the member untick it", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : (input as Request).url;
      if (url.includes("/me/device/")) {
        return jsonResponse(200, {
          user_code: "ABCD-EFGH", device_label: "PC", status: "pending",
          created_at: "2026-06-05T00:00:00Z", expires_at: "2026-06-05T00:10:00Z",
        });
      }
      if (url.endsWith("/me/allocations")) {
        return jsonResponse(200, [
          { id: "p", resource_model: "azure/pro", display_name: "Pro", status: "active" },
          { id: "d", resource_model: "azure/day", display_name: "Day", status: "active" },
        ]);
      }
      if (url.endsWith("/catalog/model-roles")) {
        return jsonResponse(200, {
          configured: true, install_default: "azure/day",
          models: {
            "azure/day": { role: "everyday", cost_multiple: 1 },
            "azure/pro": { role: "advanced", cost_multiple: 6 },
          },
        });
      }
      return jsonResponse(404, { error: {} });
    });
    renderPage("ABCD-EFGH");
    const day = await screen.findByRole("checkbox", { name: /Day/ });
    await waitFor(() => expect(day).toBeChecked());
    expect(screen.getByRole("checkbox", { name: /Pro/ })).not.toBeChecked();
    expect(screen.getByText("進階・花費約 6 倍")).toBeInTheDocument();
    fireEvent.click(day);
    expect(day).not.toBeChecked();
    expect(screen.getByRole("button", { name: "授權這台裝置" })).toBeDisabled();
  });
});
