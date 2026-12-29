export interface AdminPage {
  to: string;
  label: string;
}
export interface AdminSection {
  label: string;
  pages: [AdminPage, ...AdminPage[]]; // the first page is where the section opens
}

/** Spec 062: every admin page belongs to exactly one of four sections. URLs keep
 * their old shape so bookmarks still work; only the grouping is new. */
export const ADMIN_SECTIONS: AdminSection[] = [
  {
    label: "總覽",
    pages: [
      { to: "/admin", label: "總覽" },
      { to: "/admin/observability/usage", label: "用量" },
      { to: "/admin/observability/records", label: "逐筆記錄" },
      { to: "/admin/observability/audit", label: "稽核紀錄" },
    ],
  },
  {
    label: "成員",
    pages: [
      { to: "/admin/member", label: "成員" },
      { to: "/admin/group", label: "群組" },
      { to: "/admin/group/rules", label: "自動加入規則" },
      { to: "/admin/observability/allocations", label: "個別模型設定" },
    ],
  },
  {
    label: "模型",
    pages: [
      { to: "/admin/model", label: "模型" },
      { to: "/admin/model/prices", label: "定價" },
      { to: "/admin/providers", label: "供應商" },
    ],
  },
  {
    label: "設定",
    pages: [
      { to: "/admin/observability/budget", label: "預算與額度" },
      { to: "/admin/access", label: "登入與存取" },
      { to: "/admin/oauth", label: "應用授權" },
      { to: "/admin/notifications", label: "通知" },
      { to: "/admin/observability/anomaly", label: "異常偵測" },
      { to: "/admin/observability/quota", label: "配額池" },
      { to: "/admin/observability/rebalance", label: "重新平衡記錄" },
    ],
  },
];

/** The page a URL belongs to: the longest match, so /admin/group/rules is not a group. */
export function findAdminPage(pathname: string): { section: AdminSection; page: AdminPage } | null {
  let best: { section: AdminSection; page: AdminPage } | null = null;
  for (const section of ADMIN_SECTIONS) {
    for (const page of section.pages) {
      const hit =
        pathname === page.to || (page.to !== "/admin" && pathname.startsWith(`${page.to}/`));
      if (hit && page.to.length > (best?.page.to.length ?? 0)) best = { section, page };
    }
  }
  return best;
}
