import { fullName } from "@/lib/person";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import * as React from "react";
import { Link, useNavigate } from "react-router-dom";

import { OrgRulesCard } from "@/components/org-rules-card";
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
import { useMoney } from "@/contexts/money";
import { ApiError, api } from "@/lib/api-client";
import { ORGS_KEY, type Organization, useOrganizations } from "@/lib/organizations";

export function AdminOrganizationsPage() {
  const orgs = useOrganizations();
  const { format } = useMoney();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [open, setOpen] = React.useState(false);
  const [name, setName] = React.useState("");
  const create = useMutation<Organization, ApiError>({
    mutationFn: () => api("/admin/organizations", { method: "POST", body: JSON.stringify({ name }) }),
    onSuccess: (o) => {
      void queryClient.invalidateQueries({ queryKey: ORGS_KEY });
      navigate(`/admin/organizations/${o.id}`);
    },
  });

  return (
    <div className="container mx-auto max-w-4xl space-y-6 py-8">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h1 className="text-2xl font-bold">組織</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            每個組織有自己的成員、群組與管理者，彼此看不到對方的資料。只有一個組織時，其他頁面不會出現組織。
          </p>
        </div>
        <Button onClick={() => setOpen(true)}>新增組織</Button>
      </div>

      {orgs.error && <p className="text-sm text-destructive">讀不到組織：{orgs.error.message}</p>}
      {orgs.isLoading && <p className="text-sm text-muted-foreground">載入中…</p>}
      {!!orgs.data?.length && (
        <Table className="responsive-table">
          <TableHeader>
            <TableRow>
              <TableHead>名稱</TableHead>
              <TableHead>人數</TableHead>
              <TableHead>今年已用</TableHead>
              <TableHead>管理者</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {orgs.data.map((o) => (
              <TableRow key={o.id}>
                <TableCell data-label="名稱" className="font-medium">
                  <Link to={`/admin/organizations/${o.id}`} className="break-words text-primary hover:underline">
                    {o.name}
                  </Link>
                  {o.is_default && <Badge variant="outline" className="ml-2">預設</Badge>}
                  {o.disabled && <Badge variant="secondary" className="ml-2">已停用</Badge>}
                </TableCell>
                <TableCell data-label="人數">{o.member_count}</TableCell>
                <TableCell data-label="今年已用" className="tabular-nums">
                  {format(o.spent_usd)}
                  {o.limit_usd !== null && `／${format(o.limit_usd)}`}
                </TableCell>
                <TableCell data-label="管理者" className="text-muted-foreground">
                  {o.admins.length ? o.admins.map(fullName).join("、") : "由平台管理者代管"}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}

      {orgs.data && orgs.data.length > 1 && <OrgRulesCard orgs={orgs.data} />}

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
              <DialogTitle>新增組織</DialogTitle>
              <DialogDescription>現有的成員都留在原本的組織。建立後再加入成員、指定管理者。</DialogDescription>
            </DialogHeader>
            <div>
              <Label htmlFor="org-name">名稱</Label>
              <Input id="org-name" className="mt-1" maxLength={64} value={name} onChange={(e) => setName(e.target.value)} />
            </div>
            {create.error && (
              <p className="text-sm text-destructive">
                {create.error.code === "name_taken" ? "已經有同名的組織，換一個名稱。" : create.error.message}
              </p>
            )}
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
