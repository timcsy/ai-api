import * as React from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";

import { RosterGroups } from "@/components/roster-groups";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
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
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useToast } from "@/components/ui/use-toast";
import { useMoney } from "@/contexts/money";
import { ApiError, api } from "@/lib/api-client";
import { GROUPS_KEY, type GroupSummary, groupPeriod, useGroups } from "@/lib/groups";
import { useOrgNames } from "@/lib/organizations";

export function AdminGroupsPage() {
  const groups = useGroups();
  const { format } = useMoney();
  const orgNames = useOrgNames();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const { toast } = useToast();
  const [open, setOpen] = React.useState(false);
  const [name, setName] = React.useState("");
  const [roster, setRoster] = React.useState(false);

  const create = useMutation<GroupSummary, ApiError>({
    mutationFn: () => api<GroupSummary>("/admin/groups", { method: "POST", body: JSON.stringify({ name }) }),
    onSuccess: (g) => {
      void queryClient.invalidateQueries({ queryKey: GROUPS_KEY });
      navigate(`/admin/group/${g.id}`);
    },
    onError: (e) =>
      toast({
        title: "沒有建立成功",
        description: e.code === "name_taken" ? "已經有同名的群組，換一個名稱。" : e.message,
        variant: "destructive",
      }),
  });

  return (
    <div className="container mx-auto max-w-4xl space-y-6 py-8">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h1 className="text-2xl font-bold">群組</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            把人分組，再決定哪些群組可以用哪些模型。一個人可以在很多群組。
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {!!groups.data?.length && (
            <Button variant="outline" onClick={() => setRoster(true)}>
              用名冊分組
            </Button>
          )}
          <Button onClick={() => setOpen(true)}>新增群組</Button>
        </div>
      </div>

      {groups.error && <p className="text-sm text-destructive">讀不到群組：{groups.error.message}</p>}
      {groups.isLoading && <p className="text-sm text-muted-foreground">載入中…</p>}
      {groups.data?.length === 0 && (
        <p className="rounded-md border p-6 text-center text-sm text-muted-foreground">
          還沒有群組。先新增一個，再把人加進去。
        </p>
      )}
      {!!groups.data?.length && (
        <Table className="responsive-table">
          <TableHeader>
            <TableRow>
              <TableHead>名稱</TableHead>
              <TableHead>人數</TableHead>
              <TableHead>期間</TableHead>
              <TableHead>額度</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {groups.data.map((g) => (
              <TableRow key={g.id}>
                <TableCell data-label="名稱" className="font-medium">
                  <Link to={`/admin/group/${g.id}`} className="break-words text-primary hover:underline">
                    {g.name}
                  </Link>
                  {orgNames && g.org_id && (
                    <span className="block text-xs font-normal text-muted-foreground">{orgNames[g.org_id]}</span>
                  )}
                </TableCell>
                <TableCell data-label="人數">{g.member_count}</TableCell>
                <TableCell data-label="期間" className="text-muted-foreground">
                  {groupPeriod(g)}
                  {!g.active && (
                    <Badge variant="outline" className="ml-2">
                      目前無效
                    </Badge>
                  )}
                </TableCell>
                <TableCell data-label="額度" className="tabular-nums">
                  {g.total_usd ? `${format(g.used_usd)}／${format(g.total_usd)}` : "—"}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}

      {roster && <RosterGroups onClose={() => setRoster(false)} />}

      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <form
            className="space-y-4"
            onSubmit={(e) => {
              e.preventDefault();
              create.mutate();
            }}
          >
            <DialogHeader>
              <DialogTitle>新增群組</DialogTitle>
              <DialogDescription>只需要名稱，其他的之後再填。</DialogDescription>
            </DialogHeader>
            <div>
              <Label htmlFor="group-name">名稱</Label>
              <Input
                id="group-name"
                className="mt-1"
                maxLength={64}
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </div>
            <DialogFooter>
              <Button type="submit" disabled={!name.trim() || create.isPending}>
                建立
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
