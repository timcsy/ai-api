import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";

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
import { Checkbox } from "@/components/ui/checkbox";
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
import { ApiError, api } from "@/lib/api-client";
import {
  GROUPS_KEY,
  type GroupSummary,
  JOINED_BY,
  fromLocalInput,
  groupPeriod,
  toLocalInput,
} from "@/lib/groups";

interface Person {
  id: string;
  email: string;
  display_name: string | null;
}
interface GroupDetail extends GroupSummary {
  models: { slug: string; display_name: string; effect: "allowed" | "denied" }[];
  members: (Person & { source: string })[];
}
interface Effect extends Omit<Person, "id"> {
  member_id: string;
  gains: string[];
  loses: string[];
}

export function AdminGroupDetailPage() {
  const id = useParams<{ id: string }>().id ?? "";
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const { toast } = useToast();
  const [dialog, setDialog] = React.useState<"edit" | "add" | "delete" | null>(null);
  const [leaving, setLeaving] = React.useState<Person | null>(null);

  const query = useQuery<GroupDetail, ApiError>({
    queryKey: [...GROUPS_KEY, id],
    queryFn: () => api<GroupDetail>(`/admin/groups/${id}`),
  });
  const asking = dialog === "delete" || leaving !== null;
  const impact = useQuery<{ people: Effect[] }, ApiError>({
    queryKey: [...GROUPS_KEY, id, "impact"],
    queryFn: () => api<{ people: Effect[] }>(`/admin/groups/${id}/impact`),
    enabled: asking,
    staleTime: 0,
  });

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: GROUPS_KEY });
    void queryClient.invalidateQueries({ queryKey: ["admin", "members"] });
  };
  const failed = (e: ApiError) => toast({ title: "沒有成功", description: e.message, variant: "destructive" });

  const remove = useMutation<void, ApiError, string>({
    mutationFn: (mid) => api<void>(`/admin/groups/${id}/members/${mid}`, { method: "DELETE" }),
    onSuccess: () => {
      setLeaving(null);
      refresh();
    },
    onError: failed,
  });
  const destroy = useMutation<void, ApiError>({
    mutationFn: () => api<void>(`/admin/groups/${id}?confirm=true`, { method: "DELETE" }),
    onSuccess: () => {
      navigate("/admin/group");
      refresh();
      void queryClient.invalidateQueries({ queryKey: ["admin", "catalog-models-admin"] });
    },
    onError: failed,
  });

  const g = query.data;
  if (!g) {
    return (
      <div className="container mx-auto max-w-4xl space-y-4 py-8">
        <Link to="/admin/group" className="text-sm text-muted-foreground hover:underline">
          ← 回群組
        </Link>
        <p>{query.error ? "找不到這個群組，可能已經刪除。" : "載入中…"}</p>
      </div>
    );
  }
  const effects = (impact.data?.people ?? []).filter((p) => !leaving || p.member_id === leaving.id);

  return (
    <div className="container mx-auto max-w-4xl space-y-6 py-8">
      <Link to="/admin/group" className="text-sm text-muted-foreground hover:underline">
        ← 回群組
      </Link>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h1 className="break-words text-2xl font-bold">{g.name}</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            {groupPeriod(g)}
            {!g.active && (
              <Badge variant="outline" className="ml-2">
                目前無效
              </Badge>
            )}
          </p>
          {g.note && <p className="mt-2 whitespace-pre-wrap break-words text-sm">{g.note}</p>}
        </div>
        <div className="flex gap-2">
          <Button variant="outline" onClick={() => setDialog("edit")}>
            編輯
          </Button>
          <Button variant="outline" onClick={() => setDialog("delete")}>
            刪除
          </Button>
        </div>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-lg">模型</CardTitle>
          <CardDescription>這個群組會影響哪些模型。到模型頁的「誰可以用」修改。</CardDescription>
        </CardHeader>
        <CardContent>
          {g.models.length === 0 ? (
            <p className="text-sm text-muted-foreground">沒有。這個群組目前只用來分類。</p>
          ) : (
            <ul className="space-y-1 text-sm">
              {g.models.map((m) => (
                <li key={m.slug}>
                  <Link to={`/admin/model/${m.slug}`} className="text-primary hover:underline">
                    {m.display_name}
                  </Link>
                  ：{m.effect === "allowed" ? "群組成員可以用" : "群組成員不能用"}
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      <section className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-lg font-semibold">成員（{g.members.length}）</h2>
          <Button onClick={() => setDialog("add")}>加入成員</Button>
        </div>
        {g.members.length === 0 ? (
          <p className="rounded-md border p-6 text-center text-sm text-muted-foreground">
            還沒有人。可以手動加入，或到
            <Link to="/admin/group/rules" className="mx-1 text-primary underline">
              自動加入規則
            </Link>
            設定。
          </p>
        ) : (
          <Table className="responsive-table">
            <TableHeader>
              <TableRow>
                <TableHead>帳號</TableHead>
                <TableHead>名稱</TableHead>
                <TableHead>如何加入</TableHead>
                <TableHead className="text-right">操作</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {g.members.map((m) => (
                <TableRow key={m.id}>
                  <TableCell data-label="帳號">
                    <Link to={`/admin/member/${m.id}`} className="break-all text-primary hover:underline">
                      {m.email}
                    </Link>
                  </TableCell>
                  <TableCell data-label="名稱">{m.display_name}</TableCell>
                  <TableCell data-label="如何加入">{JOINED_BY[m.source] ?? m.source}</TableCell>
                  <TableCell data-label="操作" className="text-right">
                    <Button variant="ghost" size="sm" aria-label={`移出 ${m.email}`} onClick={() => setLeaving(m)}>
                      移出
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </section>

      {dialog === "edit" && <EditGroup group={g} onClose={() => setDialog(null)} onSaved={refresh} />}
      {dialog === "add" && (
        <AddPeople
          groupId={id}
          inside={new Set(g.members.map((m) => m.id))}
          onClose={() => setDialog(null)}
          onSaved={refresh}
        />
      )}

      <AlertDialog
        open={asking}
        onOpenChange={(open) => {
          if (!open) {
            setDialog(null);
            setLeaving(null);
          }
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {leaving ? `把 ${leaving.email} 移出「${g.name}」？` : `刪除「${g.name}」？`}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {leaving
                ? "帳號和其他群組不受影響。之後規則也不會把這個人加回來，要手動加入。"
                : "成員的帳號不受影響，但群組刪除後無法復原。"}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <Effects loading={impact.isFetching} failed={impact.isError} people={effects} />
          <AlertDialogFooter>
            <AlertDialogCancel>取消</AlertDialogCancel>
            <AlertDialogAction
              disabled={!impact.isSuccess || impact.isFetching}
              onClick={(e) => {
                e.preventDefault();
                if (leaving) remove.mutate(leaving.id);
                else destroy.mutate();
              }}
            >
              {leaving ? "移出" : "刪除"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}

/** What changes for whom, before it happens. */
function Effects({ loading, failed, people }: { loading: boolean; failed: boolean; people: Effect[] }) {
  if (loading) return <p className="text-sm text-muted-foreground">正在計算影響…</p>;
  if (failed) return <p className="text-sm text-destructive">算不出影響，請關掉再試一次。</p>;
  if (people.length === 0) return <p className="text-sm">不會改變任何人能用的模型。</p>;
  return (
    <div className="text-sm">
      <p className="font-medium">{people.length} 個人能用的模型會改變：</p>
      <ul className="mt-1 max-h-48 space-y-1 overflow-y-auto">
        {people.map((p) => (
          <li key={p.member_id} className="break-all">
            {p.email}
            {p.loses.length > 0 && <>：不能再用 {p.loses.join("、")}</>}
            {p.gains.length > 0 && <>：變成可以用 {p.gains.join("、")}</>}
          </li>
        ))}
      </ul>
    </div>
  );
}

function EditGroup({ group, onClose, onSaved }: { group: GroupDetail; onClose: () => void; onSaved: () => void }) {
  const [name, setName] = React.useState(group.name);
  const [note, setNote] = React.useState(group.note ?? "");
  const [starts, setStarts] = React.useState(toLocalInput(group.starts_at));
  const [ends, setEnds] = React.useState(toLocalInput(group.ends_at));
  const save = useMutation<unknown, ApiError>({
    mutationFn: () =>
      api(`/admin/groups/${group.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          name,
          note: note.trim() || null,
          starts_at: fromLocalInput(starts),
          ends_at: fromLocalInput(ends),
        }),
      }),
    onSuccess: () => {
      onSaved();
      onClose();
    },
  });
  const badPeriod = !!starts && !!ends && ends <= starts;
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <DialogHeader>
            <DialogTitle>編輯群組</DialogTitle>
            <DialogDescription>期間以外，這個群組對模型的規則不生效。</DialogDescription>
          </DialogHeader>
          <div>
            <Label htmlFor="g-name">名稱</Label>
            <Input id="g-name" className="mt-1" maxLength={64} value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          <div>
            <Label htmlFor="g-note">說明（選填）</Label>
            <Input id="g-note" className="mt-1" maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <Label htmlFor="g-start">開始（選填）</Label>
              <Input
                id="g-start"
                type="datetime-local"
                className="mt-1"
                value={starts}
                onChange={(e) => setStarts(e.target.value)}
              />
            </div>
            <div>
              <Label htmlFor="g-end">結束（選填）</Label>
              <Input
                id="g-end"
                type="datetime-local"
                className="mt-1"
                value={ends}
                onChange={(e) => setEnds(e.target.value)}
              />
            </div>
          </div>
          {badPeriod && <p className="text-sm text-destructive">結束要晚於開始。</p>}
          {save.error && (
            <p className="text-sm text-destructive">
              {save.error.code === "name_taken" ? "已經有同名的群組，換一個名稱。" : save.error.message}
            </p>
          )}
          <DialogFooter>
            <Button type="submit" disabled={!name.trim() || badPeriod || save.isPending}>
              儲存
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function AddPeople({
  groupId,
  inside,
  onClose,
  onSaved,
}: {
  groupId: string;
  inside: Set<string>;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [term, setTerm] = React.useState("");
  const [chosen, setChosen] = React.useState<Set<string>>(new Set());
  const people = useQuery<(Person & { status: string })[], ApiError>({
    queryKey: ["admin", "members"],
    queryFn: () => api("/admin/members"),
  });
  const add = useMutation<unknown, ApiError>({
    mutationFn: () =>
      api(`/admin/groups/${groupId}/members`, {
        method: "POST",
        body: JSON.stringify({ member_ids: [...chosen] }),
      }),
    onSuccess: () => {
      onSaved();
      onClose();
    },
  });
  const wanted = term.trim().toLowerCase();
  const shown = (people.data ?? []).filter(
    (p) =>
      !inside.has(p.id) &&
      p.status === "active" &&
      `${p.email} ${p.display_name ?? ""}`.toLowerCase().includes(wanted),
  );
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>加入成員</DialogTitle>
          <DialogDescription>已經在群組裡的人不會列出來。</DialogDescription>
        </DialogHeader>
        <Input aria-label="搜尋成員" placeholder="搜尋帳號或名稱" value={term} onChange={(e) => setTerm(e.target.value)} />
        <div className="max-h-64 overflow-y-auto rounded-md border">
          {shown.map((p) => (
            <label key={p.id} className="flex cursor-pointer items-center gap-2 p-2 text-sm hover:bg-muted">
              <Checkbox
                checked={chosen.has(p.id)}
                onCheckedChange={(on) => {
                  const next = new Set(chosen);
                  if (on) next.add(p.id);
                  else next.delete(p.id);
                  setChosen(next);
                }}
              />
              <span className="min-w-0 break-all">
                {p.email}
                {p.display_name && p.display_name !== p.email && (
                  <span className="text-muted-foreground">（{p.display_name}）</span>
                )}
              </span>
            </label>
          ))}
          {shown.length === 0 && (
            <p className="p-3 text-sm text-muted-foreground">{people.isLoading ? "載入中…" : "沒有符合的人。"}</p>
          )}
        </div>
        {add.error && <p className="text-sm text-destructive">{add.error.message}</p>}
        <DialogFooter>
          <Button disabled={chosen.size === 0 || add.isPending} onClick={() => add.mutate()}>
            加入 {chosen.size} 人
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
