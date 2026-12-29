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

function mockRequest(suggested: "public" | "own") {
  const bodies: unknown[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = typeof input === "string" ? input : (input as Request).url;
    if (url.endsWith("/approve")) {
      bodies.push(JSON.parse(String(init?.body)));
      return jsonResponse(204, null);
    }
    if (url.includes("/me/device/ABCD-EFGH")) {
      return jsonResponse(200, {
        user_code: "ABCD-EFGH", device_label: "Codex on host-x", status: "pending",
        created_at: "2026-06-05T00:00:00Z", expires_at: "2026-06-05T00:10:00Z",
        suggested_computer: suggested,
      });
    }
    return jsonResponse(404, { error: {} });
  });
  return bodies;
}

describe("<DeviceAuthorizePage />", () => {
  it("asks whose computer it is instead of which models", async () => {
    const bodies = mockRequest("own");
    renderPage("ABCD-EFGH");
    expect(await screen.findByText("Codex on host-x")).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /自己的電腦/ })).toBeChecked();
    fireEvent.click(screen.getByRole("radio", { name: /公用電腦/ }));
    fireEvent.click(screen.getByRole("button", { name: "授權這台裝置" }));
    await waitFor(() => expect(bodies).toEqual([{ computer: "public" }]));
  });

  it("preselects the shared computer when several people signed in on it", async () => {
    const bodies = mockRequest("public");
    renderPage("ABCD-EFGH");
    expect(await screen.findByRole("radio", { name: /公用電腦/ })).toBeChecked();
    expect(screen.getByText(/有其他人在同名的電腦登入過/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "授權這台裝置" }));
    await waitFor(() => expect(bodies).toEqual([{ computer: "public" }]));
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
});
