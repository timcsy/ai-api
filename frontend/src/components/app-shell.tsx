import { Github, Menu } from "lucide-react";
import { useState } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";

import { AdminNav } from "@/components/admin-nav";
import { CurrencySwitch } from "@/components/currency-switch";
import { OrgSwitch } from "@/components/org-switch";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import {
  Sheet,
  SheetContent,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";
import { useAuth } from "@/contexts/auth";
import { useIsMobile } from "@/hooks/use-mobile";
import { ADMIN_SECTIONS, ORG_SECTIONS } from "@/lib/admin-sections";
import { useRunsOneOrg } from "@/lib/organizations";
import { cn } from "@/lib/utils";

const GITHUB_URL = "https://github.com/timcsy/ai-api";

const navLinkClass = ({ isActive }: { isActive: boolean }) =>
  cn(
    "text-sm font-medium transition-colors hover:text-foreground",
    isActive ? "text-foreground" : "text-muted-foreground",
  );

type For = "everyone" | "group managers" | "admins";
const MAIN_NAV: { to: string; label: string; for: For }[] = [
  { to: "/dashboard", label: "首頁", for: "everyone" },
  { to: "/start", label: "開始使用", for: "everyone" },
  { to: "/catalog", label: "模型目錄", for: "everyone" },
  { to: "/groups", label: "我的群組", for: "group managers" },
  { to: "/admin", label: "管理", for: "admins" },
];
const navFor = (who: { isAdmin: boolean; managesGroups: boolean }) =>
  MAIN_NAV.filter(
    (n) => n.for === "everyone" || (n.for === "admins" ? who.isAdmin : who.managesGroups),
  );

export function AppShell() {
  const { member, logout } = useAuth();
  const isMobile = useIsMobile();
  const isAdmin = member?.is_admin === true || member?.is_org_admin === true;
  const managesGroups = member?.manages_groups === true;
  // A login name made from a join code means little to its owner; their own name does.
  const name = member?.is_temporary ? `${member.display_name}（${member.email}）` : member?.email;
  const who = member?.org_name ? `${name}・${member.org_name}` : name;

  return (
    <div className="min-h-screen flex flex-col bg-muted/30">
      <header className="sticky top-0 z-40 w-full border-b bg-background/95 backdrop-blur supports-[backdrop-filter]:bg-background/60">
        {isMobile ? (
          <MobileHeader isAdmin={isAdmin} managesGroups={managesGroups} email={who} onLogout={() => void logout()} />
        ) : (
          <DesktopHeader isAdmin={isAdmin} managesGroups={managesGroups} email={who} onLogout={() => void logout()} />
        )}
      </header>
      <main className="flex-1">
        <Outlet />
      </main>
    </div>
  );
}

function DesktopHeader({
  isAdmin,
  managesGroups,
  email,
  onLogout,
}: {
  isAdmin: boolean;
  managesGroups: boolean;
  email: string | undefined;
  onLogout: () => void;
}) {
  // Only surface the admin sub-nav while actually inside the admin area —
  // it shouldn't clutter a member-facing page just because you're an admin.
  const onAdminRoute = useLocation().pathname.startsWith("/admin");
  return (
    <>
      <div className="container mx-auto flex h-14 items-center">
        <div className="mr-6 flex items-center space-x-2">
          <span className="font-bold">AI API Manager</span>
        </div>
        <nav className="flex items-center space-x-6">
          {navFor({ isAdmin, managesGroups }).map((n) => (
            <NavLink key={n.to} to={n.to} className={navLinkClass}>
              {n.label}
            </NavLink>
          ))}
        </nav>
        <div className="ml-auto flex items-center space-x-3">
          <a
            href={GITHUB_URL}
            target="_blank"
            rel="noreferrer"
            aria-label="在 GitHub 給個星星 ⭐"
            title="喜歡的話到 GitHub 給個星星 ⭐"
            className="inline-flex items-center gap-1.5 text-sm text-muted-foreground transition-colors hover:text-foreground"
          >
            <Github className="h-5 w-5" />
            <span className="hidden sm:inline">Star</span>
          </a>
          <Separator orientation="vertical" className="h-6" />
          <span className="max-w-64 truncate text-sm text-muted-foreground" title={email} data-testid="member-email">
            {email}
          </span>
          <Separator orientation="vertical" className="h-6" />
          <Button variant="outline" size="sm" onClick={onLogout}>
            登出
          </Button>
        </div>
      </div>
      {isAdmin && onAdminRoute && <AdminNav />}
    </>
  );
}

function MobileHeader({
  isAdmin,
  managesGroups,
  email,
  onLogout,
}: {
  isAdmin: boolean;
  managesGroups: boolean;
  email: string | undefined;
  onLogout: () => void;
}) {
  const [open, setOpen] = useState(false);
  const close = () => setOpen(false);
  const sections = useRunsOneOrg() ? ORG_SECTIONS : ADMIN_SECTIONS;
  const mainItems = navFor({ isAdmin: false, managesGroups });

  return (
    <div className="container mx-auto flex h-14 items-center justify-between">
      <span className="font-bold">AI API Manager</span>
      <Sheet open={open} onOpenChange={setOpen}>
        <SheetTrigger asChild>
          <Button variant="ghost" size="icon" aria-label="開啟選單">
            <Menu className="h-5 w-5" />
          </Button>
        </SheetTrigger>
        <SheetContent side="right" className="w-72 overflow-y-auto">
          <SheetTitle>選單</SheetTitle>
          <nav className="flex flex-col gap-1">
            {mainItems.map((n) => (
              <NavLink
                key={n.to}
                to={n.to}
                onClick={close}
                className="rounded-md px-2 py-2 text-sm font-medium hover:bg-muted"
              >
                {n.label}
              </NavLink>
            ))}
          </nav>
          {isAdmin && (
            <div className="border-t pt-3">
              <nav aria-label="管理" className="space-y-3">
                {sections.map((s) => (
                  <div key={s.label}>
                    <div className="px-2 text-xs text-muted-foreground">管理・{s.label}</div>
                    <div className="flex flex-wrap">
                      {s.pages.map((p) => (
                        <Link key={p.to} to={p.to} onClick={close} className="rounded-md px-2 py-2 text-sm hover:bg-muted">
                          {p.label}
                        </Link>
                      ))}
                    </div>
                  </div>
                ))}
              </nav>
              <div className="flex flex-wrap items-center gap-2 px-2 pt-3">
                <OrgSwitch />
                <CurrencySwitch />
              </div>
            </div>
          )}
          <div className="mt-auto border-t pt-3 space-y-3">
            <div className="truncate px-2 text-sm text-muted-foreground" data-testid="member-email">
              {email}
            </div>
            <Button
              variant="outline"
              size="sm"
              className="w-full"
              onClick={() => {
                close();
                onLogout();
              }}
            >
              登出
            </Button>
            <a
              href={GITHUB_URL}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1.5 px-2 text-sm text-muted-foreground hover:text-foreground"
            >
              <Github className="h-5 w-5" />
              <span>給個星星 ⭐</span>
            </a>
          </div>
        </SheetContent>
      </Sheet>
    </div>
  );
}
