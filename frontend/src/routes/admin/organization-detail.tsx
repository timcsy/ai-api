import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import * as React from "react";
import { Link, useParams } from "react-router-dom";

import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { OrgBudgetCard } from "@/components/org-budget-card";
import { useAuth } from "@/contexts/auth";
import { ApiError, api } from "@/lib/api-client";
import { ORGS_KEY, type Organization } from "@/lib/organizations";

type Person = { id: string; email: string; display_name: string | null; status: string; is_temporary?: boolean };
type Ask = "off" | "on" | { remove: Organization["admins"][number] } | null;

/** For platform admins: any organisation. */
export function AdminOrganizationDetailPage() {
  const { id = "" } = useParams();
  return <OrganizationPage url={`/admin/organizations/${id}`} id={id} platform />;
}

/** For whoever runs one: their own. */
export function MyOrganizationPage() {
  return <OrganizationPage url="/admin/organization" id="mine" platform={false} />;
}

function OrganizationPage({ url, id, platform }: { url: string; id: string; platform: boolean }) {
  const queryClient = useQueryClient();
  const { member } = useAuth();
  const [adding, setAdding] = React.useState(false);
  const [ask, setAsk] = React.useState<Ask>(null);
  const [name, setName] = React.useState<string | null>(null);
  const key = [...ORGS_KEY, id];
  const org = useQuery<Organization, ApiError>({ queryKey: key, queryFn: () => api(url) });
  const change = useMutation<Organization, ApiError, { method: string; path?: string; body?: unknown }>({
    mutationFn: ({ method, path = "", body }) =>
      api(url + path, { method, body: body === undefined ? undefined : JSON.stringify(body) }),
    onSuccess: (o) => {
      queryClient.setQueryData(key, o);
      void queryClient.invalidateQueries({ queryKey: ORGS_KEY, exact: true });
      setAdding(false);
      setName(null);
    },
  });

  if (org.isLoading) return <div className="container mx-auto py-8">載入中…</div>;
  if (!org.data) {
    return (
      <div className="container mx-auto max-w-3xl space-y-4 py-8">
        <p>{org.error?.status === 404 ? "找不到這個組織。" : `讀不到組織：${org.error?.message}`}</p>
      </div>
    );
  }
  const o = org.data;
  return (
    <div className="container mx-auto max-w-3xl space-y-6 py-8">
      {platform && (
        <Link to="/admin/organizations" className="text-sm text-muted-foreground hover:underline">
          ← 回組織
        </Link>
      )}
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h1 className="break-words text-2xl font-bold">{o.name}</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            {o.member_count} 人{o.disabled && <Badge variant="secondary" className="ml-2">已停用</Badge>}
          </p>
        </div>
        {platform && (
          <div className="flex gap-2">
            <Button variant="outline" onClick={() => setName(o.name)}>
              改名
            </Button>
            {!o.is_default && (
              <Button variant="outline" onClick={() => setAsk(o.disabled ? "on" : "off")}>
                {o.disabled ? "重新啟用" : "停用"}
              </Button>
            )}
          </div>
        )}
      </div>
      {change.error && name === null && !adding && (
        <p className="text-sm text-destructive">沒有成功：{change.error.message}</p>
      )}

      <OrgBudgetCard org={o} platform={platform} change={change} />

      <Card>
        <CardHeader>
          <CardTitle className="text-lg">管理者</CardTitle>
          <CardDescription>
            可以管理這個組織的成員、群組、規則，並查看用量與紀錄；看不到其他組織、供應商金鑰與平台設定。
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          {o.admins.length === 0 ? (
            <p className="text-sm text-muted-foreground">還沒有。目前由平台管理者代管。</p>
          ) : (
            <ul className="divide-y">
              {o.admins.map((a) => (
                <li key={a.id} className="flex items-center justify-between gap-2 py-2 text-sm">
                  <span className="min-w-0 break-all">
                    {a.display_name || a.email}
                    {a.display_name && a.display_name !== a.email && (
                      <span className="text-muted-foreground">（{a.email}）</span>
                    )}
                  </span>
                  <Button size="sm" variant="ghost" onClick={() => setAsk({ remove: a })}>
                    取消管理
                  </Button>
                </li>
              ))}
            </ul>
          )}
          <Button variant="outline" onClick={() => setAdding(true)}>
            指定管理者
          </Button>
        </CardContent>
      </Card>

      {adding && (
        <PickAdmin
          org={platform ? o.id : null}
          already={new Set(o.admins.map((a) => a.id))}
          error={change.error?.message}
          onClose={() => setAdding(false)}
          onPick={(member_id) => change.mutate({ method: "POST", path: "/admins", body: { member_id } })}
        />
      )}

      <Dialog open={name !== null} onOpenChange={(open) => !open && setName(null)}>
        <DialogContent>
          <form
            className="space-y-4"
            onSubmit={(e) => {
              e.preventDefault();
              change.mutate({ method: "PATCH", body: { name } });
            }}
          >
            <DialogHeader>
              <DialogTitle>改名</DialogTitle>
              <DialogDescription>只改顯示的名稱，成員與資料不變。</DialogDescription>
            </DialogHeader>
            <div>
              <Label htmlFor="org-rename">名稱</Label>
              <Input
                id="org-rename"
                className="mt-1"
                maxLength={64}
                value={name ?? ""}
                onChange={(e) => setName(e.target.value)}
              />
            </div>
            {change.error && (
              <p className="text-sm text-destructive">
                {change.error.code === "name_taken" ? "已經有同名的組織，換一個名稱。" : change.error.message}
              </p>
            )}
            <Button type="submit" disabled={!name?.trim() || change.isPending}>
              儲存
            </Button>
          </form>
        </DialogContent>
      </Dialog>

      <AlertDialog open={ask !== null} onOpenChange={(open) => !open && setAsk(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {ask === "off" ? `停用「${o.name}」？` : ask === "on" ? `重新啟用「${o.name}」？` : "取消這位管理者？"}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {ask === "off"
                ? `${o.member_count} 位成員會立即無法登入與使用金鑰。資料都會保留，可以隨時重新啟用。`
                : ask === "on"
                  ? "成員與金鑰會立即恢復可用；個別停用的帳號維持停用。"
                  : ask && explain(ask.remove.id === member?.id, o.admins.length === 1)}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>不要</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                if (ask === "off" || ask === "on") change.mutate({ method: "PATCH", body: { disabled: ask === "off" } });
                else if (ask) change.mutate({ method: "DELETE", path: `/admins/${ask.remove.id}` });
              }}
            >
              確認
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}

function explain(self: boolean, last: boolean): string {
  const who = self ? "你會失去這個組織的管理權限，" : "帳號仍是這個組織的成員，";
  return who + (last ? "而且之後就沒有管理者了，要請平台管理者重新指定。" : "其他管理者不受影響。");
}

function PickAdmin({
  org,
  already,
  error,
  onClose,
  onPick,
}: {
  org: string | null;
  already: Set<string>;
  error?: string;
  onClose: () => void;
  onPick: (id: string) => void;
}) {
  const [term, setTerm] = React.useState("");
  const people = useQuery<Person[], ApiError>({
    queryKey: [...ORGS_KEY, org ?? "mine", "people"],
    queryFn: () => api(org ? `/admin/members?org_id=${org}` : "/admin/members"),
  });
  const wanted = term.trim().toLowerCase();
  const shown = (people.data ?? []).filter(
    (p) =>
      !already.has(p.id) &&
      !p.is_temporary &&
      p.status === "active" &&
      `${p.email} ${p.display_name ?? ""}`.toLowerCase().includes(wanted),
  );
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>指定管理者</DialogTitle>
          <DialogDescription>只能選這個組織的成員；暫時帳號不能當管理者。</DialogDescription>
        </DialogHeader>
        <Input aria-label="搜尋成員" placeholder="搜尋帳號或名稱" value={term} onChange={(e) => setTerm(e.target.value)} />
        <ul className="max-h-64 divide-y overflow-y-auto rounded-md border">
          {shown.map((p) => (
            <li key={p.id} className="flex items-center justify-between gap-2 p-2 text-sm">
              <span className="min-w-0 break-all">
                {p.email}
                {p.display_name && p.display_name !== p.email && (
                  <span className="text-muted-foreground">（{p.display_name}）</span>
                )}
              </span>
              <Button size="sm" variant="outline" onClick={() => onPick(p.id)}>
                指定
              </Button>
            </li>
          ))}
          {shown.length === 0 && (
            <li className="p-3 text-sm text-muted-foreground">
              {people.isLoading ? "載入中…" : people.error ? `讀不到成員：${people.error.message}` : "沒有符合的人。"}
            </li>
          )}
        </ul>
        {error && <p className="text-sm text-destructive">沒有成功：{error}</p>}
      </DialogContent>
    </Dialog>
  );
}
