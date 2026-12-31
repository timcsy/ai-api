import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { fullName } from "@/lib/person";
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
import { DescribeRules, type RuleDraft } from "@/components/describe-rules";
import { GroupPicker } from "@/components/group-picker";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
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
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { useToast } from "@/components/ui/use-toast";
import { ApiError, api } from "@/lib/api-client";
import {
  type Conditions,
  GROUPS_KEY,
  type JoinRule,
  describeConditions,
  plainPattern,
  useGroups,
} from "@/lib/groups";

const RULES_KEY = ["admin", "join-rules"];

export function AdminJoinRulesPage() {
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const [editing, setEditing] = React.useState<JoinRule | "new" | null>(null);
  const [draft, setDraft] = React.useState<RuleDraft | null>(null);
  const [asking, setAsking] = React.useState<{ rule: JoinRule; action: "delete" | "take-out" } | null>(null);
  const groups = useGroups();
  const rules = useQuery<JoinRule[], ApiError>({
    queryKey: RULES_KEY,
    queryFn: () => api<JoinRule[]>("/admin/join-rules"),
  });
  const names = new Map((groups.data ?? []).map((g) => [g.id, g.name]));

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: RULES_KEY });
    void queryClient.invalidateQueries({ queryKey: GROUPS_KEY });
    void queryClient.invalidateQueries({ queryKey: ["admin", "members"] });
  };
  const failed = (e: ApiError) => toast({ title: "沒有成功", description: e.message, variant: "destructive" });
  const toggle = useMutation<unknown, ApiError, JoinRule>({
    mutationFn: (r) =>
      api(`/admin/join-rules/${r.id}`, { method: "PATCH", body: JSON.stringify({ enabled: !r.enabled }) }),
    onSuccess: refresh,
    onError: failed,
  });
  const act = useMutation<unknown, ApiError, NonNullable<typeof asking>>({
    mutationFn: ({ rule, action }) =>
      api(`/admin/join-rules/${rule.id}${action === "delete" ? "" : "/members"}`, { method: "DELETE" }),
    onSuccess: () => {
      setAsking(null);
      refresh();
    },
    onError: failed,
  });

  return (
    <div className="container mx-auto max-w-4xl space-y-6 py-8">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h1 className="text-2xl font-bold">自動加入規則</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            每次登入時檢查，所有符合的規則都會生效。手動移出的人不會被加回來。
          </p>
        </div>
        <Button onClick={() => setEditing("new")}>新增規則</Button>
      </div>

      <DescribeRules onPick={setDraft} />

      {rules.error && <p className="text-sm text-destructive">讀不到規則：{rules.error.message}</p>}
      {rules.isLoading && <p className="text-sm text-muted-foreground">載入中…</p>}
      {rules.data?.length === 0 && (
        <p className="rounded-md border p-6 text-center text-sm text-muted-foreground">
          還沒有規則。例如：用 Google 登入的人，自動加入某個群組。
        </p>
      )}
      {rules.data?.map((r) => (
        <Card key={r.id}>
          <CardHeader className="pb-2">
            <div className="flex items-start justify-between gap-3">
              <CardTitle className="min-w-0 break-words text-lg">{r.name}</CardTitle>
              <div className="flex shrink-0 items-center gap-2 text-sm">
                <Switch
                  aria-label={`啟用 ${r.name}`}
                  checked={r.enabled}
                  disabled={toggle.isPending || r.group_ids.length === 0}
                  onCheckedChange={() => toggle.mutate(r)}
                />
                {r.enabled ? "啟用中" : "已停用"}
              </div>
            </div>
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            <p className="break-words">{describeConditions(r.conditions)}</p>
            <div className="flex flex-wrap items-center gap-1">
              加入：
              {r.group_ids.map((g) => (
                <Badge key={g} variant="secondary">
                  {names.get(g) ?? "…"}
                </Badge>
              ))}
              {r.group_ids.length === 0 && <span className="text-destructive">原本的群組已刪除，請編輯</span>}
            </div>
            <p className="text-muted-foreground">目前有 {r.joined} 人是由這條規則加入。</p>
            <div className="flex flex-wrap gap-2">
              <Button size="sm" variant="outline" onClick={() => setEditing(r)}>
                編輯
              </Button>
              {r.joined > 0 && (
                <Button size="sm" variant="outline" onClick={() => setAsking({ rule: r, action: "take-out" })}>
                  移出由它加入的人
                </Button>
              )}
              <Button size="sm" variant="outline" onClick={() => setAsking({ rule: r, action: "delete" })}>
                刪除
              </Button>
            </div>
          </CardContent>
        </Card>
      ))}

      {editing && (
        <RuleForm rule={editing === "new" ? null : editing} onClose={() => setEditing(null)} onSaved={refresh} />
      )}

      {draft && <RuleForm rule={null} draft={draft} onClose={() => setDraft(null)} onSaved={refresh} />}

      <AlertDialog open={asking !== null} onOpenChange={(open) => !open && setAsking(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {asking?.action === "delete" ? `刪除「${asking.rule.name}」？` : `移出 ${asking?.rule.joined} 人？`}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {asking?.action === "delete"
                ? "已經加入的人會留在群組裡。"
                : "這些人會離開群組，之後規則也不會把他們加回來。"}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>取消</AlertDialogCancel>
            <AlertDialogAction
              disabled={act.isPending}
              onClick={(e) => {
                e.preventDefault();
                if (asking) act.mutate(asking);
              }}
            >
              {asking?.action === "delete" ? "刪除" : "移出"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}

const NAME_KINDS = {
  name_starts: "開頭是",
  name_ends: "結尾是",
  name_contains: "包含",
  name_pattern: "符合樣式（進階）",
  login_pattern: "連同 @ 後面符合樣式（進階）",
} as const;
type NameKind = keyof typeof NAME_KINDS;
const isNameKind = (k: string): k is NameKind => k in NAME_KINDS;

interface Preview {
  matched: number;
  joining: number;
  already_in: number;
  taken_out: number;
  members: { id: string; email: string; display_name: string | null }[];
}

function RuleForm({
  rule,
  draft,
  onClose,
  onSaved,
}: {
  rule: JoinRule | null;
  draft?: RuleDraft;
  onClose: () => void;
  onSaved: () => void;
}) {
  const from = rule ?? draft;
  const old = from?.conditions ?? {};
  const oldKind = Object.keys(old).find(isNameKind);
  const [name, setName] = React.useState(from?.name ?? "");
  const [everyone, setEveryone] = React.useState(!!old.everyone);
  const [signin, setSignin] = React.useState<string>(old.signin ?? "any");
  const [domain, setDomain] = React.useState(old.email_domain ?? "");
  const [kind, setKind] = React.useState<NameKind>(oldKind ?? "name_starts");
  const [text, setText] = React.useState(oldKind ? plainPattern(old[oldKind] ?? "") : "");
  const [groupIds, setGroupIds] = React.useState<string[]>(from?.group_ids ?? []);
  const [apply, setApply] = React.useState(true);

  // Conditions this form has no field for (converted from old rules) are kept.
  const conditions: Conditions = everyone
    ? { everyone: true }
    : {
        ...Object.fromEntries(
          Object.entries(old).filter(([k]) => !isNameKind(k) || (k !== oldKind && k !== kind)),
        ),
        everyone: undefined,
        signin: signin === "any" ? undefined : (signin as Conditions["signin"]),
        email_domain: domain.trim() || undefined,
        ...(text.trim() ? { [kind]: text.trim() } : {}),
      };
  const body = JSON.stringify({ conditions, group_ids: groupIds });
  const ready = Object.values(conditions).some(Boolean) && groupIds.length > 0;

  // Wait for a pause in typing before asking who would be covered.
  const [asked, setAsked] = React.useState("");
  React.useEffect(() => {
    const t = setTimeout(() => setAsked(ready ? body : ""), 400);
    return () => clearTimeout(t);
  }, [body, ready]);
  const preview = useQuery<Preview, ApiError>({
    queryKey: [...RULES_KEY, "preview", asked],
    queryFn: () => api<Preview>("/admin/join-rules/preview", { method: "POST", body: asked }),
    enabled: asked !== "",
    retry: false,
    staleTime: 0,
  });
  const current = ready && asked === body ? preview : null;

  const save = useMutation<unknown, ApiError>({
    mutationFn: async () => {
      const values = JSON.stringify({
        name: name.trim(),
        ...JSON.parse(body),
        ...(draft && { description: draft.description }),
      });
      const saved = await api<JoinRule>(rule ? `/admin/join-rules/${rule.id}` : "/admin/join-rules", {
        method: rule ? "PATCH" : "POST",
        body: values,
      });
      if (apply && current?.data?.joining) {
        await api(`/admin/join-rules/${saved.id}/apply`, { method: "POST" });
      }
    },
    onSuccess: () => {
      onSaved();
      onClose();
    },
  });
  const unseen = Object.keys(old).some((k) => k === "email_suffix" || (isNameKind(k) && k !== oldKind));

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{rule ? "編輯規則" : draft ? "檢查規則" : "新增規則"}</DialogTitle>
          <DialogDescription>填了的條件都要符合才算。</DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          {rule?.description && <p className="break-words text-sm text-muted-foreground">原本的描述：{rule.description}</p>}
          {unseen && <p className="break-words rounded-md border p-2 text-sm">完整條件：{describeConditions(old)}</p>}
          <div>
            <Label htmlFor="r-name">規則名稱</Label>
            <Input id="r-name" className="mt-1" maxLength={64} value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          <label className="flex items-center gap-2 text-sm">
            <Checkbox checked={everyone} onCheckedChange={(on) => setEveryone(on === true)} />
            所有人都符合
          </label>
          {!everyone && (
            <>
              <div>
                <Label htmlFor="r-signin">登入方式</Label>
                <Select value={signin} onValueChange={setSignin}>
                  <SelectTrigger id="r-signin" className="mt-1">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="any">不限</SelectItem>
                    <SelectItem value="google">用 Google 登入</SelectItem>
                    <SelectItem value="password">用帳號密碼登入</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div>
                <Label htmlFor="r-domain">email 網域（@ 後面）</Label>
                <Input
                  id="r-domain"
                  className="mt-1"
                  placeholder="example.edu.tw"
                  value={domain}
                  onChange={(e) => setDomain(e.target.value)}
                />
                <p className="mt-1 text-xs text-muted-foreground">只對用 Google 登入、已驗證的 email 有效。</p>
              </div>
              <div>
                <Label htmlFor="r-text">帳號（@ 前面）</Label>
                <div className="mt-1 flex flex-wrap gap-2">
                  <Select value={kind} onValueChange={(v) => setKind(v as NameKind)}>
                    <SelectTrigger className="w-full sm:w-52" aria-label="帳號比對方式">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {Object.entries(NAME_KINDS).map(([k, label]) => (
                        <SelectItem key={k} value={k}>
                          {label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                  <Input id="r-text" className="min-w-0 flex-1" value={text} onChange={(e) => setText(e.target.value)} />
                </div>
              </div>
            </>
          )}
          <GroupPicker label="加入這些群組" value={groupIds} onChange={setGroupIds} />

          <div aria-live="polite" className="rounded-md bg-muted/60 p-3 text-sm">
            {!ready && "填好條件並選擇群組後，這裡會列出既有成員中有誰符合。"}
            {ready && !current?.data && !current?.error && "正在計算…"}
            {current?.error && (
              <span className="text-destructive">
                這個條件不能用：
                {kind.endsWith("pattern") && text ? "樣式寫法有誤，或檢查起來太慢。" : current.error.message}
              </span>
            )}
            {current?.data && <PreviewResult data={current.data} apply={apply} setApply={setApply} />}
          </div>
          {save.error && <p className="text-sm text-destructive">沒有儲存成功：{save.error.message}</p>}
        </div>
        <DialogFooter>
          <Button disabled={!name.trim() || !current?.data || save.isPending} onClick={() => save.mutate()}>
            儲存
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function PreviewResult({
  data,
  apply,
  setApply,
}: {
  data: Preview;
  apply: boolean;
  setApply: (on: boolean) => void;
}) {
  return (
    <div className="space-y-2">
      <p>
        既有成員有 {data.matched} 人符合
        {data.already_in > 0 && `，${data.already_in} 人已經在群組`}
        {data.taken_out > 0 && `，${data.taken_out} 人曾被手動移出、不會加回`}。
      </p>
      {data.joining > 0 && (
        <>
          <label className="flex items-start gap-2">
            <Checkbox checked={apply} onCheckedChange={(on) => setApply(on === true)} />
            儲存後立刻讓這 {data.joining} 人加入（不勾選則等他們下次登入）
          </label>
          <ul className="max-h-32 overflow-y-auto break-all text-muted-foreground">
            {data.members.map((m) => (
              <li key={m.id}>{fullName(m)}</li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
