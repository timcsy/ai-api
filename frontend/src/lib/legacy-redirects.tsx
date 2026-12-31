import { generatePath, Navigate, Route, useLocation, useParams } from "react-router-dom";

/**
 * Pages move; bookmarks, mails and printed handouts do not. Every URL that ever
 * worked keeps working. Returning React elements keeps the call site compatible
 * with `<Routes>`.
 */
type Redirect = { from: string; to: string };

const MEMBER_REDIRECTS: Redirect[] = [
  { from: "/apps", to: "/start" },
  { from: "/apps/:appId", to: "/start/:appId" },
  { from: "/keys", to: "/start#keys" },
  { from: "/usage", to: "/dashboard#usage" },
  { from: "/allocations", to: "/dashboard#usage" },
  { from: "/dashboard/allocations/:id", to: "/dashboard/models/:id" },
];

const ADMIN_REDIRECTS: Redirect[] = [
  { from: "/admin/catalog-manage", to: "/admin/model" },
  { from: "/admin/model-access", to: "/admin/model" },
  { from: "/admin/catalog", to: "/admin/model" },
  { from: "/admin/allocations", to: "/admin/member" },
  { from: "/admin/observability/allocations", to: "/admin/member" },
  { from: "/admin/_legacy/catalog-manage", to: "/admin/model" },
  { from: "/admin/model/sources", to: "/admin/model" },
  { from: "/admin/tags", to: "/admin/group" },
  { from: "/admin/tag", to: "/admin/group" },
  { from: "/admin/tag/rules", to: "/admin/group/rules" },
  { from: "/admin/tag/:name", to: "/admin/group" },
  { from: "/admin/usage", to: "/admin/observability/usage" },
  { from: "/admin/quota-pool", to: "/admin/observability/budget" },
  { from: "/admin/observability/quota", to: "/admin/observability/budget" },
  { from: "/admin/rebalance-log", to: "/admin/observability/budget" },
  { from: "/admin/rebalance-log/:id", to: "/admin/observability/budget" },
  { from: "/admin/observability/anomaly", to: "/admin/observability/budget" },
  { from: "/admin/observability/rebalance", to: "/admin/observability/budget" },
  { from: "/admin/observability/rebalance/:id", to: "/admin/observability/budget" },
  { from: "/admin/audit", to: "/admin/observability/audit" },
  { from: "/admin/observability", to: "/admin/observability/usage" },
];

function Moved({ to }: { to: string }) {
  const { search } = useLocation();
  const params = useParams();
  const [path = "/", hash] = to.split("#");
  return (
    <Navigate replace to={{ pathname: generatePath(path, params), search, hash: hash ? `#${hash}` : "" }} />
  );
}

export function LegacyRedirectRoutes(area: "member" | "admin") {
  return (area === "admin" ? ADMIN_REDIRECTS : MEMBER_REDIRECTS).map(({ from, to }) => (
    <Route key={from} path={from} element={<Moved to={to} />} />
  ));
}
