export interface AdminPage {
  to: string;
  label: string;
  org?: true; // also for people who run one organisation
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
      { to: "/admin/observability/usage", label: "用量", org: true },
      { to: "/admin/observability/records", label: "逐筆記錄", org: true },
      { to: "/admin/observability/audit", label: "稽核紀錄", org: true },
    ],
  },
  {
    label: "成員",
    pages: [
      { to: "/admin/member", label: "成員", org: true },
      { to: "/admin/group", label: "群組", org: true },
      { to: "/admin/group/rules", label: "自動加入規則", org: true },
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
      { to: "/admin/organizations", label: "組織" },
      { to: "/admin/access", label: "登入與存取" },
      { to: "/admin/oauth", label: "應用授權" },
      { to: "/admin/notifications", label: "通知" },
      { to: "/admin/observability/anomaly", label: "異常偵測" },
      { to: "/admin/observability/quota", label: "配額池" },
      { to: "/admin/observability/rebalance", label: "重新平衡記錄" },
    ],
  },
];

const MY_ORG: AdminPage = { to: "/admin/organization", label: "我的組織", org: true };

/** What someone who runs one organisation sees: its own page first, then what is open to them. */
export const ORG_SECTIONS: AdminSection[] = ADMIN_SECTIONS.flatMap((s, i) => {
  const pages = s.pages.filter((p) => p.org);
  if (i === 0) pages.unshift(MY_ORG);
  const [first, ...rest] = pages;
  return first ? [{ label: s.label, pages: [first, ...rest] }] : [];
});

/** The page a URL belongs to: the longest match, so /admin/group/rules is not a group. */
export function findAdminPage(pathname: string, sections: AdminSection[] = ADMIN_SECTIONS): { section: AdminSection; page: AdminPage } | null {
  let best: { section: AdminSection; page: AdminPage } | null = null;
  for (const section of sections) {
    for (const page of section.pages) {
      const hit =
        pathname === page.to || (page.to !== "/admin" && pathname.startsWith(`${page.to}/`));
      if (hit && page.to.length > (best?.page.to.length ?? 0)) best = { section, page };
    }
  }
  return best;
}
