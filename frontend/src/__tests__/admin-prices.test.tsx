import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Toaster } from "@/components/ui/toaster";
import { AdminPricesPage } from "@/routes/admin/prices";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <AdminPricesPage />
        <Toaster />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(() => vi.restoreAllMocks());

const ROWS = [
  {
    provider: "azure", model: "gpt-4o-mini", slug: "azure/gpt-4o-mini",
    display_name: "GPT-4o mini", priced: true, in_catalog: true,
    current: { input_per_1k: "0.0001", output_per_1k: "0.0006", effective_from: "2026-05-01T00:00:00Z" },
  },
  {
    provider: "azure", model: "gpt-5.4-mini", slug: "azure/gpt-5.4-mini",
    display_name: "GPT-5.4 mini", priced: false, in_catalog: true, current: null,
  },
];

describe("<AdminPricesPage />", () => {
  it("says when a call costs more than the listed price", async () => {
    const surcharge = { cache_write: "1.25", long: { over: 272000, input: "2", cached: "2", output: "1.5" } };
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      jsonResponse(200, [{ ...ROWS[0]!, current: { ...ROWS[0]!.current, surcharge } }, ROWS[1]]),
    );
    renderPage();
    expect(
      await screen.findByText("單次輸入超過 272,000 tokens 時，整次的輸入 2 倍、輸出 1.5 倍；寫入快取 1.25 倍。"),
    ).toBeInTheDocument();
  });

  it("renders priced rows and 未定價 badge", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(jsonResponse(200, ROWS));
    renderPage();
    expect(await screen.findByText("azure/gpt-4o-mini")).toBeInTheDocument();
    // default display unit is per-1M: 0.0001/1K → 0.1/1M
    expect(screen.getByText("US$0.1")).toBeInTheDocument();
    expect(screen.getByText("未定價")).toBeInTheDocument();
  });

  it("converts per-1M input to per-1K and surfaces duplicate_version error", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");
    fetchMock.mockResolvedValueOnce(jsonResponse(200, ROWS)); // list
    let posted: Record<string, unknown> = {};
    fetchMock.mockImplementationOnce(async (_url, init) => {
      posted = JSON.parse((init?.body as string) ?? "{}");
      return jsonResponse(409, { detail: { error: { code: "duplicate_version", message: "該生效時間已有版本" } } });
    });
    renderPage();
    await screen.findByText("azure/gpt-5.4-mini");

    // header = 新增價格; priced row = 編輯價格; unpriced row = 設定價格
    fireEvent.click(screen.getByText("設定價格"));

    // default unit is per_1m → placeholders 0.15 / 0.60
    fireEvent.change(screen.getByPlaceholderText("0.15"), { target: { value: "0.30" } });
    fireEvent.change(screen.getByPlaceholderText("0.60"), { target: { value: "1.20" } });
    fireEvent.click(screen.getByText("新增"));

    await waitFor(() => expect(screen.getByText(/該生效時間已有版本/)).toBeInTheDocument());
    // per-1M 0.30 → per-1K 0.0003 (exact decimal shift, no float artifact)
    expect(posted.input_per_1k).toBe("0.0003");
    expect(posted.output_per_1k).toBe("0.0012");
    expect(posted.provider).toBe("azure");
    expect(posted.model).toBe("gpt-5.4-mini");
  });

  it("sends per-page price (price_unit/price_per_unit) for non-token models", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");
    fetchMock.mockResolvedValueOnce(jsonResponse(200, ROWS)); // list
    let posted: Record<string, unknown> = {};
    fetchMock.mockImplementationOnce(async (_url, init) => {
      posted = JSON.parse((init?.body as string) ?? "{}");
      return jsonResponse(201, {});
    });
    renderPage();
    await screen.findByText("azure/gpt-5.4-mini");

    fireEvent.click(screen.getByText("設定價格"));
    // token inputs 0, per-page filled
    fireEvent.change(screen.getByPlaceholderText("0.15"), { target: { value: "0" } });
    fireEvent.change(screen.getByPlaceholderText("0.60"), { target: { value: "0" } });
    fireEvent.change(screen.getByPlaceholderText("0.003"), { target: { value: "0.003" } });
    fireEvent.click(screen.getByText("新增"));

    await waitFor(() => expect(posted.price_unit).toBe("page"));
    expect(posted.price_per_unit).toBe("0.003");
  });

  it("brings in LiteLLM suggested price (replaces the old hardcoded templates)", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");
    fetchMock.mockResolvedValueOnce(jsonResponse(200, ROWS)); // list
    fetchMock.mockImplementationOnce(async (input) => {
      const url = typeof input === "string" ? input : (input as Request).url;
      expect(url).toContain("/admin/catalog/litellm/suggest/azure/gpt-5.4-mini");
      return jsonResponse(200, {
        suggested_price: { input_per_1k: "0.0025", output_per_1k: "0.01", cached_input_per_1k: "0.00125" },
      });
    });
    renderPage();
    await screen.findByText("azure/gpt-5.4-mini");
    fireEvent.click(screen.getByText("設定價格"));

    // old template UI is gone; LiteLLM bring-in is present
    expect(screen.queryByText(/常見範本/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByText("從 LiteLLM 帶入建議價"));

    // per-1K 0.0025 → per-1M 2.5 filled into the input field
    await waitFor(() => expect((screen.getByPlaceholderText("0.15") as HTMLInputElement).value).toBe("2.5"));
    expect((screen.getByPlaceholderText("0.60") as HTMLInputElement).value).toBe("10");
  });
});
