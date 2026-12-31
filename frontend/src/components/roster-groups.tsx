import * as React from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { fullName } from "@/lib/person";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { useToast } from "@/components/ui/use-toast";
import { ApiError, api } from "@/lib/api-client";
import { GROUPS_KEY, useWriter } from "@/lib/groups";

interface Suggestion {
  groups: { group_id: string; name: string; members: { id: string; email: string; display_name?: string | null }[] }[];
  unplaced: string[];
  unknown: string[];
  questions: string[];
}

/** One roster, once: a model suggests, the admin decides. */
export function RosterGroups({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const model = useWriter().data?.model ?? null;
  const [roster, setRoster] = React.useState("");
  const [consent, setConsent] = React.useState(false);
  const [skipped, setSkipped] = React.useState<Set<string>>(new Set());
  const ask = useMutation<Suggestion, ApiError>({
    mutationFn: () => api("/admin/groups/suggest", { method: "POST", body: JSON.stringify({ roster, consent }) }),
    onSuccess: () => setSkipped(new Set()),
  });
  const chosen = (ask.data?.groups ?? []).filter((g) => !skipped.has(g.group_id));
  const add = useMutation<unknown, ApiError>({
    mutationFn: async () => {
      for (const g of chosen) {
        await api(`/admin/groups/${g.group_id}/members`, {
          method: "POST",
          body: JSON.stringify({ member_ids: g.members.map((m) => m.id) }),
        });
      }
    },
    onSuccess: () => {
      toast({ title: "已加入群組" });
      onClose();
    },
    onSettled: () => void queryClient.invalidateQueries({ queryKey: GROUPS_KEY }),
  });

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>用名冊分組</DialogTitle>
          <DialogDescription>一行一人，要有帳號。結果只是建議，你確認後才會加入。</DialogDescription>
        </DialogHeader>
        {!model && <p className="text-sm">要先到「模型」設定新安裝預設的主力模型才能使用。</p>}
        {model && !ask.data && (
          <div className="space-y-4">
            <div>
              <Label htmlFor="roster">名冊</Label>
              <Textarea
                id="roster"
                rows={8}
                className="mt-1 font-mono text-sm"
                placeholder={"s1130001 王小明 A 組\ns1130002 李小華 B 組"}
                value={roster}
                onChange={(e) => setRoster(e.target.value)}
              />
            </div>
            <label className="flex items-start gap-2 text-sm">
              <Checkbox checked={consent} onCheckedChange={(on) => setConsent(on === true)} />
              <span>我了解名冊裡找得到帳號的每一行，都會原文送給 {model} 處理。不需要的個人資料請先刪掉。</span>
            </label>
            {ask.error && <p className="text-sm text-destructive">{ask.error.message}</p>}
          </div>
        )}
        {ask.data && (
          <div className="space-y-3 text-sm">
            {ask.data.groups.map((g) => (
              <label key={g.group_id} className="flex items-start gap-2 rounded-md border p-3">
                <Checkbox
                  checked={!skipped.has(g.group_id)}
                  onCheckedChange={(on) => {
                    const next = new Set(skipped);
                    if (on) next.delete(g.group_id);
                    else next.add(g.group_id);
                    setSkipped(next);
                  }}
                />
                <span className="min-w-0">
                  <span className="break-words font-medium">
                    {g.name}（{g.members.length} 人）
                  </span>
                  <span className="block max-h-32 overflow-y-auto break-all text-muted-foreground">
                    {g.members.map(fullName).join("、")}
                  </span>
                </span>
              </label>
            ))}
            {ask.data.groups.length === 0 && <p>沒有可以建議的分組。</p>}
            <Lines title="看不出該去哪一組" lines={ask.data.unplaced} />
            <Lines title="找不到帳號，沒有送出" lines={ask.data.unknown} />
            <Lines title="需要你確認" lines={ask.data.questions} />
            {add.error && <p className="text-destructive">{add.error.message}</p>}
          </div>
        )}
        <DialogFooter className="gap-2">
          {ask.data ? (
            <>
              <Button variant="outline" onClick={() => ask.reset()}>
                回去改名冊
              </Button>
              <Button disabled={chosen.length === 0 || add.isPending} onClick={() => add.mutate()}>
                加入這些群組
              </Button>
            </>
          ) : (
            <Button disabled={!model || !roster.trim() || !consent || ask.isPending} onClick={() => ask.mutate()}>
              {ask.isPending ? "分析中，約需十幾秒…" : "建議分組"}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function Lines({ title, lines }: { title: string; lines: string[] }) {
  if (lines.length === 0) return null;
  return (
    <div>
      <p className="font-medium">
        {title}（{lines.length}）
      </p>
      <ul className="max-h-32 overflow-y-auto break-all text-muted-foreground">
        {lines.map((l, i) => (
          <li key={i}>{l}</li>
        ))}
      </ul>
    </div>
  );
}
