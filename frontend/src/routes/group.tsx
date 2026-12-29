import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";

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
import { copyToClipboard } from "@/lib/clipboard";
import { fromLocalInput, groupPeriod, toLocalInput } from "@/lib/groups";
import {
  type GroupPerson,
  type JoinCode,
  MY_GROUPS_KEY,
  type MyGroupDetail,
  codeState,
  joinLink,
} from "@/lib/my-groups";

type Asking =
  | { kind: "remove" | "password"; person: GroupPerson }
  | { kind: "code"; code: JoinCode }
  | null;

/** One group, for whoever runs it. */
export function MyGroupPage() {
  const id = useParams<{ id: string }>().id ?? "";
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const [asking, setAsking] = React.useState<Asking>(null);
  const [editing, setEditing] = React.useState(false);
  const [newPassword, setNewPassword] = React.useState<{ person: GroupPerson; password: string } | null>(null);

  const key = [...MY_GROUPS_KEY, id];
  const group = useQuery<MyGroupDetail, ApiError>({ queryKey: key, queryFn: () => api(`/me/groups/${id}`) });
  const codes = useQuery<JoinCode[], ApiError>({
    queryKey: [...key, "codes"],
    queryFn: () => api(`/me/groups/${id}/codes`),
    enabled: group.isSuccess,
  });
  const refresh = () => void queryClient.invalidateQueries({ queryKey: MY_GROUPS_KEY });

  const act = useMutation<{ password?: string } | undefined, ApiError, { alsoRemove?: boolean }>({
    mutationFn: ({ alsoRemove }) => {
      if (!asking) return Promise.resolve(undefined);
      if (asking.kind === "code") {
        return api(`/me/groups/${id}/codes/${asking.code.id}?remove_joined=${!!alsoRemove}`, { method: "DELETE" });
      }
      const path = `/me/groups/${id}/members/${asking.person.id}`;
      return asking.kind === "remove"
        ? api(path, { method: "DELETE" })
        : api(`${path}/password`, { method: "POST" });
    },
    onSuccess: (r) => {
      if (asking?.kind === "password" && r?.password) setNewPassword({ person: asking.person, password: r.password });
      setAsking(null);
      refresh();
    },
    onError: (e) => toast({ title: "沒有成功", description: e.message, variant: "destructive" }),
  });

  const g = group.data;
  if (!g) {
    return (
      <div className="container mx-auto max-w-4xl space-y-4 py-8">
        <Back />
        <p>{group.error ? "找不到這個群組，或你不是它的管理者。" : "載入中…"}</p>
      </div>
    );
  }
  return (
    <div className="container mx-auto max-w-4xl space-y-6 py-8">
      <Back />
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h1 className="break-words text-2xl font-bold">{g.name}</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            {groupPeriod(g)}
            {!g.active && (
              <Badge variant="outline" className="ml-2">
                不在期間內
              </Badge>
            )}
          </p>
          {g.note && <p className="mt-2 whitespace-pre-wrap break-words text-sm">{g.note}</p>}
        </div>
        <Button variant="outline" onClick={() => setEditing(true)}>
          編輯
        </Button>
      </div>

      {g.used_percent !== null && (
        <Card>
          <CardContent className="space-y-2 p-4">
            <div className="flex items-baseline justify-between">
              <span className="text-sm text-muted-foreground">群組總額度已用</span>
              <span className="text-2xl font-bold tabular-nums">{g.used_percent}%</span>
            </div>
            <div
              role="progressbar"
              aria-label="群組總額度已用"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={Math.min(100, g.used_percent)}
              className="h-2 overflow-hidden rounded-full bg-muted"
            >
              <div className="h-full bg-primary" style={{ width: `${Math.min(100, g.used_percent)}%` }} />
            </div>
            <p className="text-xs text-muted-foreground">用完後，用加入碼建立的帳號會停止。需要更多請找平台管理員。</p>
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <CardTitle className="text-lg">加入碼</CardTitle>
          <CardDescription>
            {g.new_accounts
              ? "拿到的人不需要 email 就能建立帳號，群組結束時自動停用。"
              : "群組沒有同時設定結束時間與總額度，所以只有已有帳號的人能用。"}
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <NewCode group={g} onCreated={refresh} />
          <ul className="space-y-3">
            {codes.data?.map((c) => <CodeRow key={c.id} code={c} onDisable={() => setAsking({ kind: "code", code: c })} />)}
          </ul>
        </CardContent>
      </Card>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">成員（{g.members.length}）</h2>
        <Table className="responsive-table">
          <TableHeader>
            <TableRow>
              <TableHead>名稱</TableHead>
              <TableHead>登入名稱</TableHead>
              <TableHead>在這個群組已用</TableHead>
              <TableHead className="text-right">操作</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {g.members.map((m) => (
              <TableRow key={m.id}>
                <TableCell data-label="名稱">
                  <span className="break-words">{m.display_name ?? m.login_name}</span>
                  {m.is_manager && <Badge className="ml-2">管理者</Badge>}
                  {m.is_temporary && (
                    <Badge variant="secondary" className="ml-2">
                      暫時
                    </Badge>
                  )}
                </TableCell>
                <TableCell data-label="登入名稱" className="break-all font-mono text-xs">
                  {m.login_name}
                </TableCell>
                <TableCell data-label="在這個群組已用" className="tabular-nums">
                  {m.percent === null ? "—" : `${m.percent}%`}
                </TableCell>
                <TableCell data-label="操作" className="text-right">
                  <div className="flex flex-wrap justify-end gap-1">
                    {m.can_reset && (
                      <Button
                        variant="ghost"
                        size="sm"
                        aria-label={`重設 ${m.login_name} 的密碼`}
                        onClick={() => setAsking({ kind: "password", person: m })}
                      >
                        重設密碼
                      </Button>
                    )}
                    {!m.is_manager && (
                      <Button
                        variant="ghost"
                        size="sm"
                        aria-label={`移出 ${m.login_name}`}
                        onClick={() => setAsking({ kind: "remove", person: m })}
                      >
                        移出
                      </Button>
                    )}
                  </div>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </section>

      {editing && <Edit group={g} onClose={() => setEditing(false)} onSaved={refresh} />}
      <Confirm asking={asking} busy={act.isPending} onClose={() => setAsking(null)} onGo={(alsoRemove) => act.mutate({ alsoRemove })} />
      <Dialog open={newPassword !== null} onOpenChange={(o) => !o && setNewPassword(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>新密碼</DialogTitle>
            <DialogDescription>只顯示這一次，請交給本人。原本的登入已經登出。</DialogDescription>
          </DialogHeader>
          <dl className="space-y-2 text-sm">
            <dt className="text-muted-foreground">登入名稱</dt>
            <dd className="break-all font-mono text-lg">{newPassword?.person.login_name}</dd>
            <dt className="text-muted-foreground">密碼</dt>
            <dd className="font-mono text-lg">{newPassword?.password}</dd>
          </dl>
        </DialogContent>
      </Dialog>
    </div>
  );
}

const Back = () => (
  <Link to="/groups" className="text-sm text-muted-foreground hover:underline">
    ← 回我的群組
  </Link>
);

function CodeRow({ code: c, onDisable }: { code: JoinCode; onDisable: () => void }) {
  const [copied, setCopied] = React.useState(false);
  const state = codeState(c);
  return (
    <li className="space-y-2 rounded-md border p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className={`font-mono text-2xl font-bold tracking-wider ${state ? "text-muted-foreground line-through" : ""}`}>
          {c.code}
        </span>
        {state && <Badge variant="outline">{state}</Badge>}
      </div>
      <p className="text-sm text-muted-foreground">
        已加入 {c.uses}／{c.max_uses} 人，{groupPeriod({ starts_at: null, ends_at: c.expires_at })}
      </p>
      <div className="flex flex-wrap gap-2">
        {!state && (
          <Button
            size="sm"
            variant="outline"
            onClick={() => {
              void copyToClipboard(joinLink(c.code)).then(setCopied);
            }}
          >
            {copied ? "已複製" : "複製加入連結"}
          </Button>
        )}
        {!c.disabled && (
          <Button size="sm" variant="ghost" aria-label={`停用 ${c.code}`} onClick={onDisable}>
            停用
          </Button>
        )}
      </div>
    </li>
  );
}

function NewCode({ group, onCreated }: { group: MyGroupDetail; onCreated: () => void }) {
  const [people, setPeople] = React.useState("30");
  const [ends, setEnds] = React.useState(toLocalInput(group.ends_at));
  const create = useMutation<JoinCode, ApiError>({
    mutationFn: () => {
      // The input has minutes only; do not fall seconds short of (or past) the group's own end.
      const same = group.ends_at !== null && ends === toLocalInput(group.ends_at);
      return api(`/me/groups/${group.id}/codes`, {
        method: "POST",
        body: JSON.stringify({ max_uses: Number(people), expires_at: same ? group.ends_at : fromLocalInput(ends) }),
      });
    },
    onSuccess: onCreated,
  });
  const n = Number(people);
  const ok = Number.isInteger(n) && n >= 1 && n <= 1000 && !!ends;
  return (
    <form
      className="grid items-end gap-3 sm:grid-cols-[8rem_1fr_auto]"
      onSubmit={(e) => {
        e.preventDefault();
        create.mutate();
      }}
    >
      <div>
        <Label htmlFor="c-people">最多幾人</Label>
        <Input id="c-people" inputMode="numeric" className="mt-1" value={people} onChange={(e) => setPeople(e.target.value)} />
      </div>
      <div>
        <Label htmlFor="c-end">可以加入到</Label>
        <Input id="c-end" type="datetime-local" className="mt-1" value={ends} onChange={(e) => setEnds(e.target.value)} />
      </div>
      <Button type="submit" disabled={!ok || create.isPending}>
        產生加入碼
      </Button>
      {create.error && (
        <p className="text-sm text-destructive sm:col-span-3">
          {create.error.code === "invalid_expiry" ? "時間要在現在之後，而且不能晚於群組結束時間。" : create.error.message}
        </p>
      )}
    </form>
  );
}

function Confirm({
  asking,
  busy,
  onClose,
  onGo,
}: {
  asking: Asking;
  busy: boolean;
  onClose: () => void;
  onGo: (alsoRemove?: boolean) => void;
}) {
  // Keep the words while the dialog fades out.
  const last = React.useRef<Asking>(null);
  if (asking) last.current = asking;
  const a = asking ?? last.current;
  if (!a) return null;
  const who = a.kind === "code" ? "" : (a.person.display_name ?? a.person.login_name);
  const words = {
    remove: {
      title: `把 ${who} 移出？`,
      text:
        a.kind !== "code" && a.person.is_temporary
          ? "如果這是對方唯一的群組，帳號和金鑰會立刻停用。"
          : "對方會失去這個群組的額度，帳號不受影響。",
      go: "移出",
    },
    password: { title: `重設 ${who} 的密碼？`, text: "舊密碼立刻失效，並登出所有電腦。", go: "重設" },
    code: { title: "停用這個加入碼？", text: "之後不能再用它加入。已經加入的人預設不受影響。", go: "只停用" },
  }[a.kind];
  return (
    <AlertDialog open={asking !== null} onOpenChange={(o) => !o && onClose()}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle className="break-words">{words.title}</AlertDialogTitle>
          <AlertDialogDescription>{words.text}</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>取消</AlertDialogCancel>
          {a.kind === "code" && a.code.uses > 0 && (
            <Button variant="destructive" disabled={busy} onClick={() => onGo(true)}>
              停用並移出 {a.code.uses} 人
            </Button>
          )}
          <AlertDialogAction
            disabled={busy}
            onClick={(e) => {
              e.preventDefault();
              onGo();
            }}
          >
            {words.go}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

function Edit({ group, onClose, onSaved }: { group: MyGroupDetail; onClose: () => void; onSaved: () => void }) {
  const [name, setName] = React.useState(group.name);
  const [note, setNote] = React.useState(group.note ?? "");
  const [ends, setEnds] = React.useState(toLocalInput(group.ends_at));
  const save = useMutation<unknown, ApiError>({
    mutationFn: () =>
      api(`/me/groups/${group.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          name,
          note: note.trim() || null,
          ...(ends !== toLocalInput(group.ends_at) && { ends_at: fromLocalInput(ends) }),
        }),
      }),
    onSuccess: () => {
      onSaved();
      onClose();
    },
  });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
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
            <DialogDescription>額度與模型由平台管理員設定。</DialogDescription>
          </DialogHeader>
          <div>
            <Label htmlFor="e-name">名稱</Label>
            <Input id="e-name" className="mt-1" maxLength={64} value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          <div>
            <Label htmlFor="e-note">說明（選填，加入的人會看到）</Label>
            <Input id="e-note" className="mt-1" maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
          </div>
          {group.can_shorten && (
            <div>
              <Label htmlFor="e-end">結束（只能提早）</Label>
              <Input id="e-end" type="datetime-local" className="mt-1" value={ends} onChange={(e) => setEnds(e.target.value)} />
            </div>
          )}
          {save.error && (
            <p className="text-sm text-destructive">
              {save.error.code === "name_taken" ? "已經有同名的群組，換一個名稱。" : save.error.message}
            </p>
          )}
          <DialogFooter>
            <Button type="submit" disabled={!name.trim() || save.isPending}>
              儲存
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
