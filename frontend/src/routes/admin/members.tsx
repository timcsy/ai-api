import * as React from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { zodResolver } from "@hookform/resolvers/zod";
import { useForm } from "react-hook-form";
import { MoreHorizontal } from "lucide-react";
import { z } from "zod";

import { PersonName } from "@/components/person-name";
import { byName, fullName, matchesPerson } from "@/lib/person";
import { GroupPicker } from "@/components/group-picker";
import { Alert, AlertDescription } from "@/components/ui/alert";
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
import { Checkbox } from "@/components/ui/checkbox";
import { Textarea } from "@/components/ui/textarea";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Form, FormControl, FormField, FormItem, FormLabel, FormMessage } from "@/components/ui/form";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useToast } from "@/components/ui/use-toast";
import { Meter } from "@/components/quota-meter";
import { useMoney } from "@/contexts/money";
import { type MemberMoney, useMembersMoney } from "@/lib/admin-money";
import { ApiError, api } from "@/lib/api-client";
import { useOrgNames, useRunsOneOrg } from "@/lib/organizations";
import { statusLabel } from "@/lib/status-label";

interface MemberGroup {
  id: string;
  name: string;
}

interface AdminMember {
  id: string;
  email: string;
  display_name?: string | null;
  provider: string;
  status: string;
  is_admin: boolean;
  is_org_admin?: boolean;
  org_id?: string;
  is_temporary?: boolean;
  expires_at?: string | null;
  created_at: string;
  has_password: boolean;
  groups: MemberGroup[];
}

interface BulkOpResult {
  changed?: number;
  granted?: number;
  skipped?: number;
  failed: number;
  results: { member_id: string; status: string; reason: string | null }[];
}

const createSchema = z
  .object({
    // spec 055: 登入識別碼——帳號或 email 皆可，'@' 自由允許（不強制 email 格式）；
    // 僅結構限制：非空、不可含空白。
    email: z
      .string()
      .trim()
      .min(1, "必填")
      .refine((v) => !/\s/.test(v), "不可含空白"),
    provider: z.enum(["local_password", "external", "google_oidc"]),
    initial_password: z.string().min(12, "密碼至少 12 字元").optional().or(z.literal("")),
    send_invitation: z.boolean().default(false),
  })
  .refine(
    (data) => data.provider !== "local_password" || !!data.initial_password,
    { message: "local_password 需要初始密碼", path: ["initial_password"] },
  );

type CreateForm = z.infer<typeof createSchema>;

const CONFIRM = {
  demote: "降為一般成員？",
  promote: "升為管理員？可以看到並修改所有設定。",
  disable: "停用這個帳號？所有金鑰會停止作用，之後可以再啟用。",
  enable: "重新啟用這個帳號？",
  delete: "",
} as const;

type Sort = "spent" | "percent" | "last" | "name";

export function AdminMembersPage() {
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const runsOneOrg = useRunsOneOrg();
  const orgNames = useOrgNames();
  const { format } = useMoney();
  const [createOpen, setCreateOpen] = React.useState(false);
  const [batchCreateOpen, setBatchCreateOpen] = React.useState(false);
  const [batchDeleteOpen, setBatchDeleteOpen] = React.useState(false);
  const [batchGroupsOpen, setBatchGroupsOpen] = React.useState(false);
  const [selected, setSelected] = React.useState<Set<string>>(new Set());
  // Filters (client-side; member counts are small). search matches email/label.
  const [search, setSearch] = React.useState("");
  const [statusF, setStatusF] = React.useState("all");
  const [providerF, setProviderF] = React.useState("all");
  const [groupF, setGroupF] = React.useState("all");
  const [adminOnly, setAdminOnly] = React.useState(false);
  const [confirm, setConfirm] = React.useState<
    | { kind: "demote"; member: AdminMember }
    | { kind: "promote"; member: AdminMember }
    | { kind: "disable"; member: AdminMember }
    | { kind: "enable"; member: AdminMember }
    | { kind: "delete"; member: AdminMember }
    | null
  >(null);

  const toggleOne = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const query = useQuery<AdminMember[], ApiError>({
    queryKey: ["admin", "members"],
    queryFn: () => api<AdminMember[]>("/admin/members"),
    staleTime: 30_000,
  });

  const money = useMembersMoney(!runsOneOrg);

  const patchMut = useMutation({
    mutationFn: ({ id, body }: { id: string; body: Record<string, unknown> }) =>
      api<AdminMember>(`/admin/members/${id}`, {
        method: "PATCH",
        body: JSON.stringify(body),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["admin", "members"] });
    },
    onError: (err: ApiError) => {
      const msg =
        err.code === "last_admin_cannot_demote"
          ? "至少需保留一個 admin"
          : err.message;
      toast({ title: "操作失敗", description: msg, variant: "destructive" });
    },
  });

  const deleteMut = useMutation({
    mutationFn: (id: string) => api(`/admin/members/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["admin", "members"] });
      toast({ title: "成員已刪除" });
    },
    onError: (err: ApiError) => {
      toast({ title: "刪除失敗", description: err.message, variant: "destructive" });
    },
  });

  interface BulkDeleteResult {
    deleted: number;
    failed: number;
    results: { member_id: string; status: string; reason: string | null }[];
  }
  const bulkDeleteMut = useMutation<BulkDeleteResult, ApiError, string[]>({
    mutationFn: (ids) =>
      api<BulkDeleteResult>("/admin/members/bulk-delete", {
        method: "POST",
        body: JSON.stringify({ member_ids: ids }),
      }),
    onSuccess: (r) => {
      queryClient.invalidateQueries({ queryKey: ["admin", "members"] });
      setSelected(new Set());
      setBatchDeleteOpen(false);
      const reasons = r.results
        .filter((x) => x.status === "failed")
        .map((x) => x.reason)
        .filter(Boolean);
      toast({
        title: `已刪除 ${r.deleted} 位${r.failed ? `，${r.failed} 位失敗` : ""}`,
        description: reasons.length ? `失敗原因：${reasons.join("、")}` : undefined,
        variant: r.failed ? "destructive" : "default",
      });
    },
    onError: (err) => {
      toast({ title: "批次刪除失敗", description: err.message, variant: "destructive" });
    },
  });

  const bulkToast = (verb: string, r: BulkOpResult) => {
    const ok = r.changed ?? r.granted ?? 0;
    const parts = [`${verb} ${ok} 位`];
    if (r.skipped) parts.push(`略過 ${r.skipped}`);
    if (r.failed) parts.push(`失敗 ${r.failed}`);
    const reasons = Array.from(
      new Set(r.results.filter((x) => x.status === "failed").map((x) => x.reason).filter(Boolean)),
    );
    toast({
      title: parts.join("、"),
      description: reasons.length ? `失敗原因：${reasons.join("、")}` : undefined,
      variant: r.failed ? "destructive" : "default",
    });
    void queryClient.invalidateQueries({ queryKey: ["admin", "members"] });
    void queryClient.invalidateQueries({ queryKey: ["admin", "groups"] });
    setSelected(new Set());
  };

  const bulkStatusMut = useMutation<BulkOpResult, ApiError, { ids: string[]; status: string }>({
    mutationFn: ({ ids, status }) =>
      api<BulkOpResult>("/admin/members/bulk-status", {
        method: "POST",
        body: JSON.stringify({ member_ids: ids, status }),
      }),
    onSuccess: (r, v) => bulkToast(v.status === "disabled" ? "已停用" : "已啟用", r),
    onError: (e) => toast({ title: "批次狀態變更失敗", description: e.message, variant: "destructive" }),
  });

  const bulkGroupsMut = useMutation<BulkOpResult, ApiError, { ids: string[]; add: string[]; remove: string[] }>({
    mutationFn: ({ ids, add, remove }) =>
      api<BulkOpResult>("/admin/members/bulk-groups", {
        method: "POST",
        body: JSON.stringify({ member_ids: ids, add, remove }),
      }),
    onSuccess: (r) => {
      bulkToast("已更新群組", r);
      setBatchGroupsOpen(false);
    },
    onError: (e) => toast({ title: "批次群組失敗", description: e.message, variant: "destructive" }),
  });

  const allGroups = React.useMemo(() => {
    const seen = new Map<string, string>();
    (query.data ?? []).forEach((m) => (m.groups ?? []).forEach((g) => seen.set(g.id, g.name)));
    return Array.from(seen).sort((a, b) => a[1].localeCompare(b[1], "zh-TW"));
  }, [query.data]);

  const filtered = React.useMemo(() => {
    return (query.data ?? []).filter((m) => {
      if (!matchesPerson(m, search)) return false;
      if (statusF !== "all" && m.status !== statusF) return false;
      if (providerF !== "all" && m.provider !== providerF) return false;
      if (groupF !== "all" && !(m.groups ?? []).some((g) => g.id === groupF)) return false;
      if (adminOnly && !m.is_admin && !m.is_org_admin) return false;
      return true;
    });
  }, [query.data, search, statusF, providerF, groupF, adminOnly]);

  const [sort, setSort] = React.useState<Sort>("spent");
  const sorted = React.useMemo(() => {
    const of = (m: AdminMember) => money.data?.members[m.id];
    const value: Record<Sort, (m: AdminMember) => number> = {
      spent: (m) => of(m)?.month_usd ?? 0,
      percent: (m) => of(m)?.percent ?? -1,
      last: (m) => Date.parse(of(m)?.last_used_at ?? "") || 0,
      name: () => 0,
    };
    const recent = (m: AdminMember) => (sort === "name" ? 0 : (of(m)?.recent_usd ?? 0));
    return [...filtered].sort(
      (a, b) => value[sort](b) - value[sort](a) || recent(b) - recent(a) || byName(a, b),
    );
  }, [filtered, sort, money.data]);

  const filteredIds = filtered.map((m) => m.id);
  const allFilteredSelected = filtered.length > 0 && filteredIds.every((id) => selected.has(id));

  const performConfirmed = async () => {
    if (!confirm) return;
    const { kind, member } = confirm;
    setConfirm(null);
    if (kind === "promote") await patchMut.mutateAsync({ id: member.id, body: { is_admin: true } });
    if (kind === "demote") await patchMut.mutateAsync({ id: member.id, body: { is_admin: false } });
    if (kind === "disable") await patchMut.mutateAsync({ id: member.id, body: { status: "disabled" } });
    if (kind === "enable") await patchMut.mutateAsync({ id: member.id, body: { status: "active" } });
    if (kind === "delete") await deleteMut.mutateAsync(member.id);
  };

  return (
    <div className="container mx-auto py-8 space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-3xl font-bold">成員</h1>
        <div className="flex gap-2">
          <Button variant="outline" onClick={() => setBatchCreateOpen(true)}>批次新增</Button>
          <Button onClick={() => setCreateOpen(true)}>新增成員</Button>
        </div>
      </div>

      {money.data && (
        <p className="text-sm text-muted-foreground">
          {money.data.starts_on
            ? `個人額度從 ${money.data.starts_on} 開始計算。`
            : money.data.base_usd === null
              ? "還沒有設定年度預算，所以沒有個人額度。"
              : `每人每月額度 ${format(money.data.base_usd)}，所有模型合計。${money.data.enforced ? "用完後仍可用主力模型。" : "目前只計算，不會擋人。"}`}{" "}
          <Link to="/admin/observability/budget" className="underline">
            額度設定
          </Link>
        </p>
      )}

      {/* Filter bar — narrow the list, then select-all + batch acts on the result */}
      <div className="flex flex-wrap items-center gap-2">
        <Input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="搜尋名稱或 email"
          className="h-9 w-full sm:w-56"
        />
        <Select value={statusF} onValueChange={setStatusF}>
          <SelectTrigger className="h-9 w-[120px]"><SelectValue placeholder="狀態" /></SelectTrigger>
          <SelectContent>
            <SelectItem value="all">全部狀態</SelectItem>
            <SelectItem value="active">啟用</SelectItem>
            <SelectItem value="disabled">停用</SelectItem>
          </SelectContent>
        </Select>
        {!runsOneOrg && (
          <select
            aria-label="排序"
            className="h-9 rounded-md border border-input bg-background px-2 text-sm"
            value={sort}
            onChange={(e) => setSort(e.target.value as Sort)}
          >
            <option value="spent">花費多的在前</option>
            <option value="percent">額度快用完的在前</option>
            <option value="last">最近使用的在前</option>
            <option value="name">依名稱</option>
          </select>
        )}
        <Select value={providerF} onValueChange={setProviderF}>
          <SelectTrigger className="h-9 w-[130px]"><SelectValue placeholder="登入方式" /></SelectTrigger>
          <SelectContent>
            <SelectItem value="all">全部登入</SelectItem>
            <SelectItem value="google_oidc">Google</SelectItem>
            <SelectItem value="local_password">帳號密碼</SelectItem>
            <SelectItem value="external">外部</SelectItem>
          </SelectContent>
        </Select>
        <Select value={groupF} onValueChange={setGroupF}>
          <SelectTrigger className="h-9 w-[130px]"><SelectValue placeholder="群組" /></SelectTrigger>
          <SelectContent>
            <SelectItem value="all">全部群組</SelectItem>
            {allGroups.map(([id, name]) => (
              <SelectItem key={id} value={id}>{name}</SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Button
          variant={adminOnly ? "default" : "outline"}
          size="sm"
          className="h-9"
          onClick={() => setAdminOnly((v) => !v)}
        >
          僅管理員
        </Button>
        {(search || statusF !== "all" || providerF !== "all" || groupF !== "all" || adminOnly) && (
          <Button
            variant="ghost"
            size="sm"
            className="h-9"
            onClick={() => {
              setSearch("");
              setStatusF("all");
              setProviderF("all");
              setGroupF("all");
              setAdminOnly(false);
            }}
          >
            清除篩選
          </Button>
        )}
        <span className="text-sm text-muted-foreground ml-auto">
          {filtered.length}{query.data && filtered.length !== query.data.length ? ` / ${query.data.length}` : ""} 位
        </span>
      </div>

      {selected.size > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border bg-muted/40 px-3 py-2">
          <span className="text-sm">已選 {selected.size} 位</span>
          <div className="flex flex-wrap gap-2">
            <Button variant="ghost" size="sm" onClick={() => setSelected(new Set())}>清除選取</Button>
            <Button variant="outline" size="sm" onClick={() => bulkStatusMut.mutate({ ids: Array.from(selected), status: "active" })}>批次啟用</Button>
            <Button variant="outline" size="sm" onClick={() => bulkStatusMut.mutate({ ids: Array.from(selected), status: "disabled" })}>批次停用</Button>
            <Button variant="outline" size="sm" onClick={() => setBatchGroupsOpen(true)}>批次群組</Button>
            {!runsOneOrg && (
              <>
                <Button variant="destructive" size="sm" onClick={() => setBatchDeleteOpen(true)}>批次刪除</Button>
              </>
            )}
          </div>
        </div>
      )}

      {query.isLoading && <p className="text-muted-foreground">載入中…</p>}
      {query.error && (
        <Alert variant="destructive">
          <AlertDescription>無法載入：{query.error.message}</AlertDescription>
        </Alert>
      )}

      {query.data && (
        <Table className="responsive-table">
          <TableHeader>
            <TableRow>
              <TableHead className="w-10">
                <Checkbox
                  aria-label="全選"
                  checked={allFilteredSelected}
                  onCheckedChange={(c) =>
                    setSelected((prev) => {
                      const next = new Set(prev);
                      if (c) filteredIds.forEach((id) => next.add(id));
                      else filteredIds.forEach((id) => next.delete(id));
                      return next;
                    })
                  }
                />
              </TableHead>
              <TableHead>成員</TableHead>
              {!runsOneOrg && (
                <>
                  <TableHead className="text-right">本月花費</TableHead>
                  <TableHead>個人額度</TableHead>
                  <TableHead>最常用</TableHead>
                  <TableHead>最後使用</TableHead>
                </>
              )}
              <TableHead>群組</TableHead>
              <TableHead className="text-right">操作</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {sorted.map((m) => (
              <TableRow key={m.id} data-state={selected.has(m.id) ? "selected" : undefined}>
                <TableCell data-label="選取">
                  <Checkbox
                    aria-label={`選取 ${fullName(m)}`}
                    checked={selected.has(m.id)}
                    onCheckedChange={() => toggleOne(m.id)}
                  />
                </TableCell>
                <TableCell className="font-medium" data-label="成員">
                  <Link to={`/admin/member/${m.id}`} className="block max-w-[220px] text-primary hover:underline">
                    <PersonName person={m} />
                  </Link>
                  {orgNames && m.org_id && (
                    <span className="block text-xs font-normal text-muted-foreground">{orgNames[m.org_id]}</span>
                  )}
                  <span className="mt-1 flex flex-wrap gap-1 empty:hidden">
                    {m.status !== "active" && <Badge variant="destructive">{statusLabel(m.status)}</Badge>}
                    {m.is_admin && <Badge>管理員</Badge>}
                    {m.is_org_admin && <Badge variant="secondary">組織管理者</Badge>}
                    {m.is_temporary && (
                      <Badge variant="outline">
                        {m.expires_at && new Date(m.expires_at) <= new Date() ? "暫時（已到期）" : "暫時"}
                      </Badge>
                    )}
                  </span>
                </TableCell>
                {!runsOneOrg && <MoneyCells m={money.data?.members[m.id]} loading={money.isLoading} />}
                <TableCell data-label="群組">
                  <MemberGroupsCell groups={m.groups ?? []} />
                </TableCell>
                <TableCell className="text-right" data-label="操作">
                  {!(runsOneOrg && m.is_admin) && <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <Button variant="ghost" size="icon">
                        <MoreHorizontal className="h-4 w-4" />
                      </Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end">
                      {runsOneOrg ? null : m.is_admin ? (
                        <DropdownMenuItem
                          onClick={() => setConfirm({ kind: "demote", member: m })}
                        >
                          降為一般成員
                        </DropdownMenuItem>
                      ) : (
                        <DropdownMenuItem
                          onClick={() => setConfirm({ kind: "promote", member: m })}
                        >
                          升為管理員
                        </DropdownMenuItem>
                      )}
                      {m.status === "active" ? (
                        <DropdownMenuItem
                          onClick={() => setConfirm({ kind: "disable", member: m })}
                        >
                          停用
                        </DropdownMenuItem>
                      ) : (
                        <DropdownMenuItem
                          onClick={() => setConfirm({ kind: "enable", member: m })}
                        >
                          啟用
                        </DropdownMenuItem>
                      )}
                      {!runsOneOrg && (
                        <>
                          <DropdownMenuSeparator />
                          <DropdownMenuItem
                            className="text-destructive"
                            onClick={() => setConfirm({ kind: "delete", member: m })}
                          >
                            刪除
                          </DropdownMenuItem>
                        </>
                      )}
                    </DropdownMenuContent>
                  </DropdownMenu>}
                </TableCell>
              </TableRow>
            ))}
            {filtered.length === 0 && (
              <TableRow>
                <TableCell colSpan={runsOneOrg ? 4 : 8} className="text-center text-muted-foreground py-8">
                  {query.data.length === 0 ? "尚無成員" : "無符合條件的成員"}
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      )}

      <CreateMemberDialog open={createOpen} onOpenChange={setCreateOpen} />

      <AlertDialog open={!!confirm} onOpenChange={(open) => !open && setConfirm(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {confirm?.kind === "delete" ? "確認刪除成員" : "確認操作"}
            </AlertDialogTitle>
            <AlertDialogDescription asChild>
              {confirm?.kind === "delete" ? (
                <div className="space-y-2">
                  <p>
                    將刪除成員 <strong>{fullName(confirm.member)}</strong>，並一併撤回並移除其
                    <strong>所有金鑰</strong>。
                  </p>
                  <p>該成員正在使用的金鑰會<strong>立即失效</strong>；過往<strong>用量紀錄會保留</strong>供稽核。此操作無法復原。</p>
                </div>
              ) : (
                <span>{confirm && `${fullName(confirm.member)}：${CONFIRM[confirm.kind]}`}</span>
              )}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>取消</AlertDialogCancel>
            <AlertDialogAction onClick={() => void performConfirmed()}>確認</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <AlertDialog open={batchDeleteOpen} onOpenChange={setBatchDeleteOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>批次刪除 {selected.size} 位成員</AlertDialogTitle>
            <AlertDialogDescription asChild>
              <div className="space-y-2">
                <p>將對選取的 <strong>{selected.size}</strong> 位成員執行安全刪除，一併移除各自的金鑰。</p>
                <p>正在使用的金鑰會<strong>立即失效</strong>；過往<strong>用量紀錄會保留</strong>。刪不掉的（如自己 / 最後一位管理員）會略過並回報。此操作無法復原。</p>
              </div>
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>取消</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => void bulkDeleteMut.mutateAsync(Array.from(selected))}
            >
              確認刪除
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <BatchCreateMembersDialog open={batchCreateOpen} onOpenChange={setBatchCreateOpen} />

      {batchGroupsOpen && (
        <BatchGroupsDialog
          count={selected.size}
          pending={bulkGroupsMut.isPending}
          onClose={() => setBatchGroupsOpen(false)}
          onSubmit={(add, remove) => bulkGroupsMut.mutate({ ids: Array.from(selected), add, remove })}
        />
      )}

    </div>
  );
}

function BatchGroupsDialog({
  count,
  pending,
  onClose,
  onSubmit,
}: {
  count: number;
  pending: boolean;
  onClose: () => void;
  onSubmit: (add: string[], remove: string[]) => void;
}) {
  const [add, setAdd] = React.useState<string[]>([]);
  const [remove, setRemove] = React.useState<string[]>([]);
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>批次群組 · {count} 位</DialogTitle>
          <DialogDescription>把選取的成員加入或移出群組。</DialogDescription>
        </DialogHeader>
        <GroupPicker
          label="加入"
          value={add}
          onChange={(ids) => {
            setAdd(ids);
            setRemove(remove.filter((x) => !ids.includes(x)));
          }}
        />
        <GroupPicker
          label="移出"
          hint="移出後，自動加入規則不會把人加回來。"
          value={remove}
          onChange={(ids) => {
            setRemove(ids);
            setAdd(add.filter((x) => !ids.includes(x)));
          }}
        />
        <DialogFooter>
          <Button
            disabled={pending || (add.length === 0 && remove.length === 0)}
            onClick={() => onSubmit(add, remove)}
          >
            套用
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** Empty cells mean "nothing yet", so a dash never has to be decoded. */
function MoneyCells({ m, loading }: { m?: MemberMoney; loading: boolean }) {
  const { format } = useMoney();
  const none = <span className="text-muted-foreground">{loading ? "…" : "—"}</span>;
  return (
    <>
      <TableCell className="text-right tabular-nums" data-label="本月花費">
        {m && m.recent_usd + m.month_usd > 0 ? (
          <div>
            {format(m.month_usd)}
            <span className="block text-xs text-muted-foreground">近 30 天 {format(m.recent_usd)}</span>
            {m.group_usd + m.service_usd > 0 && (
              <span className="block text-xs text-muted-foreground">
                其中 {format(m.group_usd + m.service_usd)} 不算個人額度
              </span>
            )}
          </div>
        ) : (
          none
        )}
      </TableCell>
      <TableCell className="min-w-28" data-label="個人額度">
        {m?.percent != null ? (
          <div className="w-28 space-y-1">
            <span className="text-xs tabular-nums">{m.percent}%</span>
            <Meter percent={m.percent} label="個人額度已用" />
          </div>
        ) : (
          none
        )}
      </TableCell>
      <TableCell className="text-sm" data-label="最常用">{m?.top_model ?? none}</TableCell>
      <TableCell className="whitespace-nowrap text-sm" data-label="最後使用">
        {m?.last_used_at ? new Date(m.last_used_at).toLocaleDateString("zh-TW") : loading ? none : "30 天內沒用"}
      </TableCell>
    </>
  );
}

function MemberGroupsCell({ groups }: { groups: MemberGroup[] }) {
  return (
    <div className="flex flex-wrap gap-1">
      {groups.map((g) => (
        <Badge key={g.id} variant="secondary" className="max-w-full whitespace-normal text-left text-xs sm:max-w-64">
          <Link to={`/admin/group/${g.id}`} className="min-w-0 break-words hover:underline">
            {g.name}
          </Link>
        </Badge>
      ))}
    </div>
  );
}

interface BulkCreateResult {
  created: number;
  exists: number;
  invalid: number;
  duplicate: number;
  results: { email: string; status: string; invitation_url: string | null }[];
}

const BULK_STATUS_LABEL: Record<string, string> = {
  created: "已建立",
  exists: "已存在",
  invalid: "格式錯",
  duplicate: "重複",
};

function BatchCreateMembersDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const [emails, setEmails] = React.useState("");
  const [result, setResult] = React.useState<BulkCreateResult | null>(null);

  const mut = useMutation<BulkCreateResult, ApiError, string>({
    mutationFn: (text) =>
      api<BulkCreateResult>("/admin/members/bulk-create", {
        method: "POST",
        body: JSON.stringify({ emails: text }),
      }),
    onSuccess: (r) => {
      setResult(r);
      queryClient.invalidateQueries({ queryKey: ["admin", "members"] });
    },
    onError: (e) => toast({ title: "批次建立失敗", description: e.message, variant: "destructive" }),
  });

  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        onOpenChange(o);
        if (!o) {
          setEmails("");
          setResult(null);
        }
      }}
    >
      <DialogContent className="max-h-[85vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>批次新增成員（本地帳號）</DialogTitle>
          <DialogDescription>
            每行一個 email，逐筆建立 local_password 成員並各自產生邀請連結。
          </DialogDescription>
        </DialogHeader>
        <Textarea
          value={emails}
          onChange={(e) => setEmails(e.target.value)}
          rows={6}
          placeholder={"每行一個 email\nalice@example.com\nbob@example.com"}
        />
        <DialogFooter>
          <Button
            disabled={!emails.trim() || mut.isPending}
            onClick={() => mut.mutate(emails)}
          >
            批次建立
          </Button>
        </DialogFooter>

        {result && (
          <div className="space-y-2 border-t pt-3">
            <p className="text-sm text-muted-foreground">
              已建立 {result.created}・已存在 {result.exists}・格式錯 {result.invalid}・重複 {result.duplicate}
            </p>
            <ul className="space-y-1 text-sm">
              {result.results.map((r, i) => (
                <li key={`${r.email}-${i}`} className="flex items-center justify-between gap-2">
                  <span className="font-mono break-all">{r.email}</span>
                  <span className="flex items-center gap-2 shrink-0">
                    <Badge variant={r.status === "created" ? "default" : "secondary"}>
                      {BULK_STATUS_LABEL[r.status] ?? r.status}
                    </Badge>
                    {r.invitation_url && (
                      <a
                        href={r.invitation_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="text-primary underline text-xs"
                      >
                        邀請連結
                      </a>
                    )}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

function CreateMemberDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const form = useForm<CreateForm>({
    resolver: zodResolver(createSchema),
    defaultValues: {
      email: "",
      provider: "local_password",
      initial_password: "",
      send_invitation: false,
    },
  });

  const onSubmit = form.handleSubmit(async (values) => {
    try {
      await api("/admin/members", {
        method: "POST",
        body: JSON.stringify({
          email: values.email,
          provider: values.provider,
          initial_password: values.initial_password || undefined,
          send_invitation: values.send_invitation,
        }),
      });
      queryClient.invalidateQueries({ queryKey: ["admin", "members"] });
      toast({ title: "成員已建立" });
      onOpenChange(false);
      form.reset();
    } catch (err) {
      const e = err as ApiError;
      toast({ title: "建立失敗", description: e.message, variant: "destructive" });
    }
  });

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>新增成員</DialogTitle>
          <DialogDescription>建立後可在列表升管理員 / 停用</DialogDescription>
        </DialogHeader>
        <Form {...form}>
          <form onSubmit={onSubmit} className="space-y-4">
            <FormField
              control={form.control}
              name="email"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>帳號 / Email</FormLabel>
                  <FormControl>
                    <Input type="text" placeholder="帳號或 email" {...field} />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />
            <FormField
              control={form.control}
              name="provider"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>登入方式</FormLabel>
                  <Select value={field.value} onValueChange={field.onChange}>
                    <FormControl>
                      <SelectTrigger>
                        <SelectValue />
                      </SelectTrigger>
                    </FormControl>
                    <SelectContent>
                      <SelectItem value="local_password">local_password</SelectItem>
                      <SelectItem value="external">external</SelectItem>
                      <SelectItem value="google_oidc">google_oidc</SelectItem>
                    </SelectContent>
                  </Select>
                  <FormMessage />
                </FormItem>
              )}
            />
            {form.watch("provider") === "local_password" && (
              <FormField
                control={form.control}
                name="initial_password"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>初始密碼</FormLabel>
                    <FormControl>
                      <Input type="password" {...field} />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />
            )}
            <DialogFooter>
              <Button type="submit" disabled={form.formState.isSubmitting}>
                建立
              </Button>
            </DialogFooter>
          </form>
        </Form>
      </DialogContent>
    </Dialog>
  );
}
