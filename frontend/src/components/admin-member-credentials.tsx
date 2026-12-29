import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { KeyStatusBadge } from "@/components/key-status";
import { keyLifetime } from "@/lib/key-lifetime";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { useToast } from "@/components/ui/use-toast";
import { ApiError, api } from "@/lib/api-client";

interface AllocationRef {
  allocation_id: string;
  resource_model: string;
  display_name: string | null;
  status: string;
}
interface AppCredential {
  id: string;
  name: string;
  token_prefix: string;
  status: string;
  kind?: string | null;
  expires_at?: string | null;
  idle?: boolean;
  fixed?: boolean;
  allocations: AllocationRef[];
}

/**
 * Phase 21: admin governance of a member's application keys. Read-only list with
 * rename + revoke (no create — keys are the member's). Replaces the old
 * per-allocation "device credentials" dialog (which framed one key under a single
 * model and could silently revoke across its other models).
 */
export function AdminMemberCredentials({ memberId }: { memberId: string }) {
  const qc = useQueryClient();
  const { toast } = useToast();
  const key = ["admin", "members", memberId, "credentials"];
  const [renameId, setRenameId] = React.useState<string | null>(null);
  const [renameName, setRenameName] = React.useState("");
  const [showRevoked, setShowRevoked] = React.useState(false);

  const q = useQuery<AppCredential[], ApiError>({
    queryKey: key,
    queryFn: () => api<AppCredential[]>(`/admin/members/${memberId}/credentials`),
    enabled: !!memberId,
  });
  const invalidate = () => qc.invalidateQueries({ queryKey: key });

  const revokeMut = useMutation({
    mutationFn: (id: string) => api(`/admin/credentials/${id}`, { method: "DELETE" }),
    onSuccess: () => { invalidate(); toast({ title: "已撤回金鑰" }); },
    onError: (e: ApiError) => toast({ title: "撤回失敗", description: e.message, variant: "destructive" }),
  });
  const restoreMut = useMutation({
    mutationFn: (id: string) => api(`/admin/credentials/${id}/restore`, { method: "POST" }),
    onSuccess: () => { invalidate(); toast({ title: "已恢復金鑰", description: "原本的 token 可以繼續使用" }); },
    onError: (e: ApiError) => toast({ title: "恢復失敗", description: e.message, variant: "destructive" }),
  });
  const renameMut = useMutation({
    mutationFn: (v: { id: string; name: string }) =>
      api(`/admin/credentials/${v.id}`, { method: "PATCH", body: JSON.stringify({ name: v.name }) }),
    onSuccess: () => { setRenameId(null); invalidate(); toast({ title: "已改名" }); },
    onError: (e: ApiError) => toast({ title: "改名失敗", description: e.message, variant: "destructive" }),
  });

  const allCreds = q.data ?? [];
  const revokedCount = allCreds.filter((c) => c.status !== "active").length;
  const creds = showRevoked ? allCreds : allCreds.filter((c) => c.status === "active");

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <CardTitle className="text-lg">應用金鑰</CardTitle>
            <CardDescription>該成員的應用金鑰；可改名、撤回，或恢復因太久沒用而停用的金鑰。</CardDescription>
          </div>
          {revokedCount > 0 && (
            <div className="flex shrink-0 items-center gap-2">
              <Switch
                id="show-revoked-member-keys"
                checked={showRevoked}
                onCheckedChange={setShowRevoked}
              />
              <Label htmlFor="show-revoked-member-keys" className="text-sm">含已失效</Label>
            </div>
          )}
        </div>
      </CardHeader>
      <CardContent>
        {q.isLoading && <p className="text-muted-foreground">載入中…</p>}
        {q.isSuccess && allCreds.length === 0 && (
          <p className="text-muted-foreground py-3 text-center">此成員還沒有應用金鑰。</p>
        )}
        {q.isSuccess && allCreds.length > 0 && creds.length === 0 && (
          <p className="text-muted-foreground py-3 text-center">
            目前沒有使用中的金鑰；開啟「含已失效」可查看 {revokedCount} 把已失效的金鑰。
          </p>
        )}
        {creds.length > 0 && (
          <ul className="divide-y">
            {creds.map((c) => (
              <li key={c.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <div className="min-w-0">
                  {renameId === c.id ? (
                    <div className="flex items-center gap-1">
                      <Input className="h-7 w-40" value={renameName} maxLength={64} onChange={(e) => setRenameName(e.target.value)} />
                      <Button size="sm" className="h-7" disabled={!renameName.trim() || renameMut.isPending} onClick={() => renameMut.mutate({ id: c.id, name: renameName.trim() })}>儲存</Button>
                      <Button size="sm" variant="ghost" className="h-7" onClick={() => setRenameId(null)}>取消</Button>
                    </div>
                  ) : (
                    <div className="flex items-center gap-2">
                      <span className="font-medium">{c.name}</span>
                      <KeyStatusBadge status={c.status} idle={c.idle} />
                      <code className="font-mono text-xs text-muted-foreground">{c.token_prefix}…</code>
                    </div>
                  )}
                  <div className="mt-1 flex flex-wrap gap-1">
                    {c.fixed ? (
                      c.allocations.map((a) => (
                        <Badge key={a.allocation_id} variant="secondary" className="font-mono text-[10px]">
                          {a.display_name ?? a.resource_model}
                        </Badge>
                      ))
                    ) : (
                      <span className="text-xs text-muted-foreground">{keyLifetime(c)}</span>
                    )}
                  </div>
                </div>
                {c.status === "disabled" && (
                  <Button size="sm" variant="outline" disabled={restoreMut.isPending} onClick={() => restoreMut.mutate(c.id)}>
                    恢復
                  </Button>
                )}
                {c.status === "active" && renameId !== c.id && (
                  <div className="flex gap-1">
                    <Button size="sm" variant="ghost" onClick={() => { setRenameId(c.id); setRenameName(c.name); }}>改名</Button>
                    <Button size="sm" variant="ghost" className="text-destructive hover:text-destructive" onClick={() => revokeMut.mutate(c.id)}>撤回</Button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}
