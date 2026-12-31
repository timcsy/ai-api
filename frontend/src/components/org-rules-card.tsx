import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp } from "lucide-react";
import * as React from "react";

import { fullName } from "@/lib/person";
import { MoveMember } from "@/components/move-member";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ApiError, api } from "@/lib/api-client";
import { type Conditions, describeConditions } from "@/lib/groups";
import type { Organization } from "@/lib/organizations";

interface OrgRule {
  id: string;
  org_id: string;
  conditions: Conditions;
}

interface Suggestion {
  member_id: string;
  email: string;
  display_name: string | null;
  from_org_id: string;
  to_org_id: string;
}

const KEY = ["admin", "org-rules"];

/** Which organisation a new account belongs to, and who the rules would put elsewhere. */
export function OrgRulesCard({ orgs }: { orgs: Organization[] }) {
  const queryClient = useQueryClient();
  const names = new Map(orgs.map((o) => [o.id, o.name]));
  const [to, setTo] = React.useState("");
  const [domain, setDomain] = React.useState("");
  const [starts, setStarts] = React.useState("");
  const [moving, setMoving] = React.useState<Suggestion | null>(null);

  const rules = useQuery<OrgRule[], ApiError>({ queryKey: KEY, queryFn: () => api<OrgRule[]>("/admin/org-rules") });
  const suggestions = useQuery<Suggestion[], ApiError>({
    queryKey: [...KEY, "suggestions"],
    queryFn: () => api<Suggestion[]>("/admin/org-rules/suggestions"),
  });
  const change = useMutation<unknown, ApiError, { method: "POST" | "DELETE"; path: string; body?: object }>({
    mutationFn: ({ method, path, body }) =>
      api(`/admin/org-rules${path}`, { method, body: body && JSON.stringify(body) }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: KEY }),
  });

  const list = rules.data ?? [];
  const swap = (i: number) => {
    const ids = list.map((r) => r.id);
    ids.splice(i, 2, ids[i + 1]!, ids[i]!);
    change.mutate({ method: "POST", path: "/order", body: { ids } });
  };
  const add = (e: React.FormEvent) => {
    e.preventDefault();
    const conditions = { email_domain: domain.trim(), ...(starts.trim() && { name_starts: starts.trim() }) };
    change.mutate(
      { method: "POST", path: "", body: { org_id: to, conditions } },
      { onSuccess: () => (setDomain(""), setStarts("")) },
    );
  };
  const error = rules.error ?? suggestions.error ?? change.error;

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-lg">新帳號屬於哪個組織</CardTitle>
        <CardDescription>
          只在第一次用 Google 登入時判斷，由上而下，用第一條符合的。都不符合就進「
          {orgs.find((o) => o.is_default)?.name}」。
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-6 text-sm">
        {list.length > 0 && (
          <ol className="divide-y rounded-md border">
            {list.map((r, i) => (
              <li key={r.id} className="flex flex-wrap items-center justify-between gap-2 p-3">
                <span className="min-w-0 break-words">
                  {describeConditions(r.conditions)} → <strong>{names.get(r.org_id)}</strong>
                </span>
                <span className="flex gap-1">
                  <Button
                    size="icon"
                    variant="ghost"
                    aria-label={`第 ${i + 1} 條上移`}
                    disabled={i === 0 || change.isPending}
                    onClick={() => swap(i - 1)}
                  >
                    <ArrowUp className="h-4 w-4" />
                  </Button>
                  <Button
                    size="icon"
                    variant="ghost"
                    aria-label={`第 ${i + 1} 條下移`}
                    disabled={i === list.length - 1 || change.isPending}
                    onClick={() => swap(i)}
                  >
                    <ArrowDown className="h-4 w-4" />
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    aria-label={`刪除第 ${i + 1} 條`}
                    disabled={change.isPending}
                    onClick={() => change.mutate({ method: "DELETE", path: `/${r.id}` })}
                  >
                    刪除
                  </Button>
                </span>
              </li>
            ))}
          </ol>
        )}

        <form onSubmit={add} className="grid gap-3 sm:grid-cols-[1fr_1fr_1fr_auto] sm:items-end">
          <div>
            <Label htmlFor="or-domain">email 網域（@ 後面）</Label>
            <Input id="or-domain" className="mt-1" placeholder="example.edu.tw" value={domain}
              onChange={(e) => setDomain(e.target.value)} />
          </div>
          <div>
            <Label htmlFor="or-starts">帳號開頭（可不填）</Label>
            <Input id="or-starts" className="mt-1" value={starts} onChange={(e) => setStarts(e.target.value)} />
          </div>
          <div>
            <Label htmlFor="or-to">屬於</Label>
            <select
              id="or-to"
              className="mt-1 h-10 w-full rounded-md border border-input bg-background px-3"
              value={to}
              onChange={(e) => setTo(e.target.value)}
            >
              <option value="">選擇組織</option>
              {orgs.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.name}
                </option>
              ))}
            </select>
          </div>
          <Button type="submit" disabled={!domain.trim() || !to || change.isPending}>
            新增
          </Button>
        </form>
        {error && <p className="text-destructive">沒有成功：{error.message}</p>}

        {!!suggestions.data?.length && (
          <div className="space-y-2">
            <h3 className="font-medium">這 {suggestions.data.length} 人的 email 符合另一個組織</h3>
            <p className="text-muted-foreground">不會自動更換，由你逐一確認。</p>
            <ul className="max-h-96 divide-y overflow-y-auto rounded-md border">
              {suggestions.data.map((s) => (
                <li key={s.member_id} className="flex flex-wrap items-center justify-between gap-2 p-3">
                  <span className="min-w-0 break-all">
                    {fullName(s)}：{names.get(s.from_org_id)} → {names.get(s.to_org_id)}
                  </span>
                  <Button size="sm" variant="outline" onClick={() => setMoving(s)}>
                    看改變
                  </Button>
                </li>
              ))}
            </ul>
          </div>
        )}
        {moving && (
          <MoveMember
            member={{ id: moving.member_id, email: moving.email, display_name: moving.display_name }}
            to={{ id: moving.to_org_id, name: names.get(moving.to_org_id) ?? "" }}
            onClose={() => setMoving(null)}
          />
        )}
      </CardContent>
    </Card>
  );
}
