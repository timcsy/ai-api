import { Link, useLocation } from "react-router-dom";

import { CurrencySwitch } from "@/components/currency-switch";
import { OrgSwitch } from "@/components/org-switch";
import { ADMIN_SECTIONS, ORG_SECTIONS, findAdminPage } from "@/lib/admin-sections";
import { useRunsOneOrg } from "@/lib/organizations";
import { cn } from "@/lib/utils";

const row = "container mx-auto flex flex-wrap items-center gap-x-5 gap-y-1 py-2";

/** The sections, then the pages of the one you are in. Wraps instead of scrolling. */
export function AdminNav() {
  const runsOneOrg = useRunsOneOrg();
  const sections = runsOneOrg ? ORG_SECTIONS : ADMIN_SECTIONS;
  const here = findAdminPage(useLocation().pathname, sections);
  return (
    <div className="border-t bg-background/60">
      <div className={row}>
      <nav aria-label="管理區" className="flex flex-wrap items-center gap-x-5 gap-y-1">
        {sections.map((s) => (
          <Link
            key={s.label}
            to={s.pages[0].to}
            aria-current={s === here?.section ? "true" : undefined}
            className={cn(
              "whitespace-nowrap text-sm transition-colors hover:text-foreground",
              s === here?.section ? "font-semibold text-foreground" : "text-muted-foreground",
            )}
          >
            {s.label}
          </Link>
        ))}
      </nav>
        <div className="ml-auto flex flex-wrap items-center gap-2">
          <OrgSwitch />
          <CurrencySwitch />
        </div>
      </div>
      {here && (
        <nav aria-label={`${here.section.label}的頁面`} className={cn(row, "border-t")}>
          {here.section.pages.map((p) => (
            <Link
              key={p.to}
              to={p.to}
              aria-current={p === here.page ? "page" : undefined}
              className={cn(
                "whitespace-nowrap rounded-md px-2 py-0.5 text-sm transition-colors hover:text-foreground",
                p === here.page ? "bg-muted font-medium text-foreground" : "text-muted-foreground",
              )}
            >
              {p.label}
            </Link>
          ))}
        </nav>
      )}
    </div>
  );
}
