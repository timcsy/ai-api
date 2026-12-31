import * as React from "react";
import { Link, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { PersonName } from "@/components/person-name";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { MemberExceptions, MemberMoneyCard } from "@/components/member-money";
import { MoveMember } from "@/components/move-member";
import { AdminMemberCredentials } from "@/components/admin-member-credentials";
import { VisibilityDiagnose } from "@/components/visibility-diagnose";
import { ApiError, api } from "@/lib/api-client";
import { useOrganizations, useRunsOneOrg } from "@/lib/organizations";
import { JOINED_BY } from "@/lib/groups";
import { statusLabel } from "@/lib/status-label";

interface AdminMember {
  id: string;
  email: string;
  display_name?: string | null;
  provider: string;
  status: string;
  is_admin: boolean;
  org_id?: string;
  is_temporary?: boolean;
  expires_at?: string | null;
  created_at: string;
}

interface VisibleModel {
  slug: string;
  display_name: string;
  provider: string;
}

interface MemberGroup {
  id: string;
  name: string;
  source: string;
  active: boolean;
}

/** Nothing while there is only one. */
function MemberOrganization({ member }: { member: AdminMember }) {
  const { data: orgs } = useOrganizations();
  const [to, setTo] = React.useState("");
  if (!orgs || orgs.length < 2) return null;
  const target = orgs.find((o) => o.id === to);
  return (
    <div className="flex flex-wrap items-center gap-2 sm:col-span-3">
      <span>
        <span className="text-muted-foreground">組織：</span>
        {orgs.find((o) => o.id === member.org_id)?.name}
      </span>
      {!member.is_temporary && (
        <select
          aria-label="換到另一個組織"
          className="h-9 max-w-full rounded-md border border-input bg-background px-2"
          value={to}
          onChange={(e) => setTo(e.target.value)}
        >
          <option value="">換到…</option>
          {orgs
            .filter((o) => o.id !== member.org_id)
            .map((o) => (
              <option key={o.id} value={o.id}>
                {o.name}
              </option>
            ))}
        </select>
      )}
      {target && <MoveMember member={member} to={target} onClose={() => setTo("")} />}
    </div>
  );
}

export function AdminMemberDetailPage() {
  const { id } = useParams<{ id: string }>();
  const memberId = id ?? "";
  const runsOneOrg = useRunsOneOrg();

  const membersQuery = useQuery<AdminMember[], ApiError>({
    queryKey: ["admin", "members"],
    queryFn: () => api<AdminMember[]>("/admin/members"),
  });
  const member = membersQuery.data?.find((m) => m.id === memberId);

  const groupsQuery = useQuery<MemberGroup[], ApiError>({
    queryKey: ["admin", "members", memberId, "groups"],
    queryFn: () => api<MemberGroup[]>(`/admin/members/${memberId}/groups`),
    enabled: !!memberId,
  });

  const visibleQuery = useQuery<VisibleModel[], ApiError>({
    queryKey: ["admin", "members", memberId, "visible-models"],
    queryFn: () => api<VisibleModel[]>(`/admin/members/${memberId}/visible-models`),
    enabled: !runsOneOrg && !!memberId && member?.status === "active",
  });

  if (membersQuery.isLoading) return <div className="container mx-auto py-8">載入中…</div>;
  if (!member) {
    return (
      <div className="container mx-auto py-8 max-w-3xl space-y-4">
        <p>找不到成員 id「{memberId}」</p>
        <Button asChild variant="outline"><Link to="/admin/member">回成員列表</Link></Button>
      </div>
    );
  }

  return (
    <div className="container mx-auto py-8 max-w-3xl space-y-4">
      <div className="text-sm">
        <Link to="/admin/member" className="text-muted-foreground hover:underline">← 回成員</Link>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-xl"><h1><PersonName person={member} /></h1></CardTitle>
        </CardHeader>
        <CardContent>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-sm">
            <div><span className="text-muted-foreground">登入方式：</span>{member.provider === "google_oidc" ? "Google" : "帳號密碼"}</div>
            <div>
              <span className="text-muted-foreground">狀態：</span>
              <Badge variant={member.status === "active" ? "default" : "secondary"}>
                {statusLabel(member.status)}
              </Badge>
            </div>
            <div>
              <span className="text-muted-foreground">管理員：</span>
              {member.is_admin ? <Badge>是</Badge> : <span className="text-muted-foreground">否</span>}
            </div>
            <div className="sm:col-span-3 text-xs text-muted-foreground">
              建立於 {new Date(member.created_at).toLocaleString("zh-TW")}
            </div>
            <MemberOrganization member={member} />
            {member.is_temporary && <TemporaryAccount memberId={member.id} expiresAt={member.expires_at ?? null} />}
          </div>
        </CardContent>
      </Card>

      {!runsOneOrg && <MemberMoneyCard memberId={memberId} />}

      <Card>
        <CardHeader>
          <CardTitle className="text-lg">群組</CardTitle>
          <CardDescription>到群組頁加入或移出</CardDescription>
        </CardHeader>
        <CardContent>
          {groupsQuery.data?.length === 0 ? (
            <p className="text-sm text-muted-foreground">不在任何群組</p>
          ) : (
            <ul className="space-y-1 text-sm">
              {groupsQuery.data?.map((g) => (
                <li key={g.id}>
                  <Link to={`/admin/group/${g.id}`} className="text-primary hover:underline">
                    {g.name}
                  </Link>
                  <span className="text-muted-foreground">
                    ：{JOINED_BY[g.source] ?? g.source}
                    {!g.active && "，目前不在期間內"}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      {!runsOneOrg && (<>
      <Card>
        <CardHeader>
          <CardTitle className="text-lg">可用模型</CardTitle>
          <CardDescription>由模型的開放範圍與所屬群組決定。</CardDescription>
        </CardHeader>
        <CardContent>
          {visibleQuery.isLoading && <p className="text-sm">載入中…</p>}
          {visibleQuery.data?.length === 0 && (
            <p className="text-sm text-muted-foreground">該成員目前看不到任何模型</p>
          )}
          {visibleQuery.data && visibleQuery.data.length > 0 && (
            <details className="text-sm">
              <summary className="cursor-pointer">可以用 {visibleQuery.data.length} 個模型</summary>
              <ul className="mt-2 space-y-1">
                {visibleQuery.data.map((m) => (
                  <li key={m.slug}>
                    <Link to={`/admin/model/${m.slug}`} className="hover:underline">
                      {m.display_name}
                    </Link>
                  </li>
                ))}
              </ul>
            </details>
          )}
          <div className="mt-3">
            <VisibilityDiagnose memberId={memberId} compact />
          </div>
        </CardContent>
      </Card>

      <MemberExceptions memberId={memberId} />
      </>)}

      <AdminMemberCredentials memberId={memberId} />

    </div>
  );
}

/** Made with a join code; an admin can keep the account after its groups end. */
function TemporaryAccount({ memberId, expiresAt }: { memberId: string; expiresAt: string | null }) {
  const queryClient = useQueryClient();
  const [sure, setSure] = React.useState(false);
  const keep = useMutation<unknown, ApiError>({
    mutationFn: () => api(`/admin/members/${memberId}/make-permanent`, { method: "POST" }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["admin"] }),
  });
  return (
    <div className="space-y-2 rounded-md border p-3 sm:col-span-3">
      <p>
        暫時帳號，{expiresAt ? `${new Date(expiresAt).toLocaleString("zh-TW")} 停用。` : "目前沒有停用時間。"}
      </p>
      {sure ? (
        <div className="space-y-2">
          <p className="text-muted-foreground">不再自動停用，並開始有每月個人額度。登入名稱與密碼不變。</p>
          <div className="flex gap-2">
            <Button size="sm" disabled={keep.isPending} onClick={() => keep.mutate()}>
              確定轉成一般成員
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setSure(false)}>
              取消
            </Button>
          </div>
        </div>
      ) : (
        <Button size="sm" variant="outline" onClick={() => setSure(true)}>
          轉成一般成員
        </Button>
      )}
      {keep.error && <p className="text-sm text-destructive">{keep.error.message}</p>}
    </div>
  );
}
