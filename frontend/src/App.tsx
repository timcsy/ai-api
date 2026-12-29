import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";

import { AdminRoute } from "@/components/admin-route";
import { AppShell } from "@/components/app-shell";
import { ProtectedRoute } from "@/components/protected-route";
import { Toaster } from "@/components/ui/toaster";
import { AuthProvider } from "@/contexts/auth";
import { MoneyProvider } from "@/contexts/money";
import { LegacyRedirectRoutes } from "@/lib/legacy-redirects";
import { AdminAllocationsPage } from "@/routes/admin/allocations";
import { AdminAnomalyPage } from "@/routes/admin/anomaly";
import { AdminAuditPage } from "@/routes/admin/audit";
import { AdminRecordsPage } from "@/routes/admin/records";
import { AdminCatalogManagePage } from "@/routes/admin/catalog-manage";
import { AdminHomePage } from "@/routes/admin/home";
import { AdminMembersPage } from "@/routes/admin/members";
import { AdminAccessPage } from "@/routes/admin/access";
import { AdminOAuthPage } from "@/routes/admin/oauth";
import { AdminNotificationsPage } from "@/routes/admin/notifications";
import { AdminMemberDetailPage } from "@/routes/admin/member-detail";
import { AdminModelPage } from "@/routes/admin/model";
import { AdminModelDetailPage } from "@/routes/admin/model-detail";
import { AdminPricesPage } from "@/routes/admin/prices";
import { AdminProvidersPage } from "@/routes/admin/providers";
import { AdminBudgetPage } from "@/routes/admin/budget";
import { AdminQuotaPoolPage } from "@/routes/admin/quota-pool";
import { AdminGroupDetailPage } from "@/routes/admin/group-detail";
import { AdminGroupsPage } from "@/routes/admin/groups";
import { AdminOrganizationDetailPage, MyOrganizationPage } from "@/routes/admin/organization-detail";
import { AdminOrganizationsPage } from "@/routes/admin/organizations";
import { AdminJoinRulesPage } from "@/routes/admin/join-rules";
import {
  AdminRebalanceLogDetailPage,
  AdminRebalanceLogListPage,
} from "@/routes/admin/rebalance-log";
import { AdminUsagePage } from "@/routes/admin/usage";
import { AllocationDetailPage } from "@/routes/allocation-detail";
import { CatalogPage } from "@/routes/catalog";
import { DeviceAuthorizePage } from "@/routes/device-authorize";
import { OAuthAuthorizePage } from "@/routes/oauth-authorize";
import { AppDetailPage } from "@/routes/app-detail";
import { StartPage } from "@/routes/start";
import { CatalogDetailPage } from "@/routes/catalog-detail";
import { DashboardPage } from "@/routes/dashboard";
import { MyGroupPage } from "@/routes/group";
import { MyGroupsPage } from "@/routes/groups";
import { JoinPage } from "@/routes/join";
import { LoginPage } from "@/routes/login";
import { NotFoundPage } from "@/routes/not-found";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: (failureCount, error) => {
        if (error instanceof Error && error.name === "ApiError") {
          const s = (error as { status?: number }).status;
          if (s === 401 || s === 403 || s === 404) return false;
        }
        return failureCount < 1;
      },
      staleTime: 30_000,
    },
  },
});

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <AuthProvider queryClient={queryClient}>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/join" element={<JoinPage />} />
            <Route element={<ProtectedRoute><MoneyProvider><AppShell /></MoneyProvider></ProtectedRoute>}>
              <Route path="/" element={<Navigate to="/dashboard" replace />} />
              <Route path="/dashboard" element={<DashboardPage />} />
              <Route path="/dashboard/models/:id" element={<AllocationDetailPage />} />
              <Route path="/device" element={<DeviceAuthorizePage />} />
              <Route path="/oauth/authorize" element={<OAuthAuthorizePage />} />
              <Route path="/catalog" element={<CatalogPage />} />
              <Route path="/catalog/*" element={<CatalogDetailPage />} />
              <Route path="/groups" element={<MyGroupsPage />} />
              <Route path="/groups/:id" element={<MyGroupPage />} />
              <Route path="/start" element={<StartPage />} />
              <Route path="/start/:appId" element={<AppDetailPage />} />
              {LegacyRedirectRoutes("member")}

              {/* Phase 5.1 — admin routes (consolidated) */}
              <Route element={<AdminRoute />}>
                {/* legacy URLs → new locations (must come before catch-alls) */}
                {LegacyRedirectRoutes("admin")}

                <Route path="/admin" element={<AdminHomePage />} />
                <Route path="/admin/model" element={<AdminModelPage />} />
                <Route path="/admin/model/prices" element={<AdminPricesPage />} />
                <Route path="/admin/model/*" element={<AdminModelDetailPage />} />
                <Route path="/admin/member" element={<AdminMembersPage />} />
                <Route path="/admin/member/:id" element={<AdminMemberDetailPage />} />
                <Route path="/admin/providers" element={<AdminProvidersPage />} />
                <Route path="/admin/access" element={<AdminAccessPage />} />
                <Route path="/admin/oauth" element={<AdminOAuthPage />} />
                <Route path="/admin/notifications" element={<AdminNotificationsPage />} />
                <Route path="/admin/organization" element={<MyOrganizationPage />} />
                <Route path="/admin/organizations" element={<AdminOrganizationsPage />} />
                <Route path="/admin/organizations/:id" element={<AdminOrganizationDetailPage />} />
                <Route path="/admin/group" element={<AdminGroupsPage />} />
                <Route path="/admin/group/rules" element={<AdminJoinRulesPage />} />
                <Route path="/admin/group/:id" element={<AdminGroupDetailPage />} />

                <Route path="/admin/observability">
                  <Route path="usage" element={<AdminUsagePage />} />
                  <Route path="records" element={<AdminRecordsPage />} />
                  <Route path="allocations" element={<AdminAllocationsPage />} />
                  <Route path="budget" element={<AdminBudgetPage />} />
                  <Route path="quota" element={<AdminQuotaPoolPage />} />
                  <Route path="anomaly" element={<AdminAnomalyPage />} />
                  <Route path="rebalance" element={<AdminRebalanceLogListPage />} />
                  <Route path="rebalance/:id" element={<AdminRebalanceLogDetailPage />} />
                  <Route path="audit" element={<AdminAuditPage />} />
                </Route>

                {/* legacy entry pages kept as no-nav components for now; nav points to new URLs.
                    These remain accessible so the catalog-manage/model-access deep features
                    aren't lost until the new Model entry is fully built. */}
                <Route path="/admin/_legacy/catalog-manage" element={<AdminCatalogManagePage />} />
              </Route>
            </Route>
            <Route path="*" element={<NotFoundPage />} />
          </Routes>
          <Toaster />
        </AuthProvider>
      </BrowserRouter>
    </QueryClientProvider>
  );
}
