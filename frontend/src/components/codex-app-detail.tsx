import * as React from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { CodexInstallCard } from "@/components/codex-install-card";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useToast } from "@/components/ui/use-toast";
import { useAuth } from "@/contexts/auth";
import { ApiError, api } from "@/lib/api-client";
import { copyToClipboard } from "@/lib/clipboard";
import { useMyModels } from "@/lib/my-models";

interface Created {
  id: string;
  name: string;
  token: string;
  token_prefix: string;
}

/** Phase 27/28: the Codex application detail — status + one-click install +
 * create-key shortcut (scoped to Agent-compatible allocations). */
export function CodexAppDetail() {
  const { member } = useAuth();
  const { toast } = useToast();
  const qc = useQueryClient();
  const baseUrl = member?.gateway_base_url ?? window.location.origin;

  const myModels = useMyModels();
  const agentModels = (myModels.data ?? []).filter((m) => m.supports_responses);

  const [createOpen, setCreateOpen] = React.useState(false);
  const [name, setName] = React.useState("Codex");
  const [fresh, setFresh] = React.useState<Created | null>(null);

  const openCreate = () => {
    setName("Codex");
    setCreateOpen(true);
  };

  const createMut = useMutation<Created, ApiError, void>({
    mutationFn: () =>
      api<Created>("/me/credentials", {
        method: "POST",
        body: JSON.stringify({ name: name.trim() }),
      }),
    onSuccess: (d) => {
      setCreateOpen(false);
      setFresh(d);
      qc.invalidateQueries({ queryKey: ["me", "credentials"] });
      toast({ title: "已建立 Codex 金鑰", description: "請立即複製 token，僅顯示一次" });
    },
    onError: (e) => toast({ title: "建立失敗", description: e.message, variant: "destructive" }),
  });

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle className="text-base">接上你的金鑰</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          {myModels.isSuccess && agentModels.length === 0 ? (
            <div className="rounded-md border border-amber-300 bg-amber-50 p-3 text-sm">
              你目前沒有可用於 Codex 的模型（需要 Agent 相容的模型）。
              請聯絡管理員開放。
            </div>
          ) : (
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant="default">可用</Badge>
              <span className="text-sm text-muted-foreground">
                你有 {agentModels.length} 個 Agent 相容的模型可用於 Codex。
              </span>
              <Button size="sm" className="ml-auto" onClick={openCreate}>
                為 Codex 建金鑰
              </Button>
            </div>
          )}
          <CodexInstallCard baseUrl={baseUrl} />
        </CardContent>
      </Card>

      <Dialog open={createOpen} onOpenChange={setCreateOpen}>
        <DialogContent className="max-h-[85vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>為 Codex 建金鑰</DialogTitle>
            <DialogDescription>
              取個名字就好，這把金鑰能用所有開放給你的模型。token 僅顯示一次。
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-3">
            <div>
              <Label htmlFor="codex-key-name">名稱</Label>
              <Input id="codex-key-name" value={name} maxLength={64} onChange={(e) => setName(e.target.value)} />
            </div>
          </div>
          <DialogFooter>
            <Button variant="ghost" onClick={() => setCreateOpen(false)}>取消</Button>
            <Button
              disabled={!name.trim() || createMut.isPending}
              onClick={() => createMut.mutate()}
            >
              {createMut.isPending ? "建立中…" : "建立"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <AlertDialog open={!!fresh} onOpenChange={(o) => !o && setFresh(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>金鑰已建立——請立即複製</AlertDialogTitle>
            <AlertDialogDescription>
              這個 token 僅顯示一次。複製後貼進 Codex 設定，或用上面的一鍵安裝自動完成。
            </AlertDialogDescription>
          </AlertDialogHeader>
          <code className="block break-all rounded bg-muted p-2 font-mono text-sm">{fresh?.token}</code>
          <AlertDialogFooter>
            <Button
              variant="outline"
              onClick={() => fresh && copyToClipboard(fresh.token).then(() => toast({ title: "已複製" }))}
            >
              複製 token
            </Button>
            <AlertDialogAction onClick={() => setFresh(null)}>完成</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
