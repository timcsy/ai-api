import { render, screen } from "@testing-library/react";
import { MemoryRouter, Routes, Route, useLocation } from "react-router-dom";
import { describe, expect, it } from "vitest";

import { LegacyRedirectRoutes } from "@/lib/legacy-redirects";

function LocationProbe() {
  const loc = useLocation();
  return <div data-testid="path">{loc.pathname + loc.search + loc.hash}</div>;
}

const cases: Array<[string, string]> = [
  ["/apps", "/start"],
  ["/apps/codex?from=mail", "/start/codex?from=mail"],
  ["/keys", "/start#keys"],
  ["/usage", "/dashboard#usage"],
  ["/allocations", "/dashboard#usage"],
  ["/dashboard/allocations/01ABC", "/dashboard/models/01ABC"],
  ["/admin/observability", "/admin/observability/usage"],
  ["/admin/catalog-manage", "/admin/model"],
  ["/admin/model-access", "/admin/model"],
  ["/admin/catalog", "/admin/model"],
  ["/admin/allocations", "/admin/member"],
  ["/admin/observability/allocations", "/admin/member"],
  ["/admin/model/sources", "/admin/model"],
  ["/admin/tags", "/admin/group"],
  ["/admin/tag", "/admin/group"],
  ["/admin/tag/rules", "/admin/group/rules"],
  ["/admin/tag/some-name", "/admin/group"],
  ["/admin/usage", "/admin/observability/usage"],
  ["/admin/quota-pool", "/admin/observability/budget"],
  ["/admin/rebalance-log", "/admin/observability/budget"],
  ["/admin/rebalance-log/abc", "/admin/observability/budget"],
  ["/admin/observability/quota", "/admin/observability/budget"],
  ["/admin/observability/rebalance", "/admin/observability/budget"],
  ["/admin/observability/rebalance/abc", "/admin/observability/budget"],
  ["/admin/observability/anomaly", "/admin/observability/budget"],
  ["/admin/audit", "/admin/observability/audit"],
];

describe("LegacyRedirectRoutes", () => {
  for (const [from, to] of cases) {
    it(`redirects ${from} → ${to}`, () => {
      render(
        <MemoryRouter initialEntries={[from]}>
          <Routes>
            {LegacyRedirectRoutes("member")}
            {LegacyRedirectRoutes("admin")}
            <Route path="*" element={<LocationProbe />} />
          </Routes>
        </MemoryRouter>,
      );
      expect(screen.getByTestId("path").textContent).toBe(to);
    });
  }
});
