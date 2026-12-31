import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { fullName } from "@/lib/person";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { useToast } from "@/components/ui/use-toast";
import { ApiError, api } from "@/lib/api-client";
import { GROUPS_KEY } from "@/lib/groups";
import { ORGS_KEY } from "@/lib/organizations";

interface Changes {
  leaves_groups: string[];
  joins_groups: string[];
  gains_models: string[];
  loses_models: string[];
  stops_running_organization: boolean;
}

/** Shows what would change, then moves one person to another organisation. */
export function MoveMember({
  member,
  to,
  onClose,
}: {
  member: { id: string; email: string; display_name?: string | null };
  to: { id: string; name: string };
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const url = `/admin/members/${member.id}/move`;
  const changes = useQuery<Changes, ApiError>({
    queryKey: ["admin", "members", member.id, "move", to.id],
    queryFn: () => api<Changes>(`${url}?to=${to.id}`),
    retry: false,
    staleTime: 0,
  });
  const move = useMutation<unknown, ApiError>({
    mutationFn: () => api(url, { method: "POST", body: JSON.stringify({ org_id: to.id }) }),
    onSuccess: () => {
      for (const queryKey of [["admin", "members"], ["admin", "org-rules"], ORGS_KEY, GROUPS_KEY]) {
        void queryClient.invalidateQueries({ queryKey });
      }
      toast({ title: `已換到「${to.name}」` });
      onClose();
    },
  });
  const c = changes.data;
  const lines: [string, string[]][] = c
    ? [
        ["會離開的群組", c.leaves_groups],
        ["會加入的群組", c.joins_groups],
        ["不能再用的模型", c.loses_models],
        ["多出來可以用的模型", c.gains_models],
      ]
    : [];
  const error = changes.error ?? move.error;

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="break-words">換到「{to.name}」？</DialogTitle>
          <DialogDescription className="break-all">{fullName(member)}</DialogDescription>
        </DialogHeader>
        <div aria-live="polite" className="space-y-2 text-sm">
          {changes.isLoading && <p>正在計算會有哪些改變…</p>}
          {lines.map(([label, names]) => (
            <p key={label} className="break-words">
              {label}：{names.length ? names.join("、") : "沒有"}
            </p>
          ))}
          {c?.stops_running_organization && <p>不再是原組織的管理者，也不會成為新組織的管理者。</p>}
          {c && <p className="text-muted-foreground">過去的用量留在原本的組織，之後的算在新組織。金鑰照樣能用。</p>}
          {error && (
            <p className="text-destructive">
              {error.code === "temporary_account" ? "暫時帳號屬於它的群組，不能換組織。" : `沒有成功：${error.message}`}
            </p>
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            取消
          </Button>
          <Button disabled={!c || move.isPending} onClick={() => move.mutate()}>
            換過去
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
