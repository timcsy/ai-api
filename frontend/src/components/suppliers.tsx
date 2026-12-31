import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";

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
import { Progress } from "@/components/ui/progress";
import { Switch } from "@/components/ui/switch";
import { useToast } from "@/components/ui/use-toast";
import { useMoney } from "@/contexts/money";
import { ApiError, api } from "@/lib/api-client";

interface SupplierModel {
  id: string;
  name: string;
  used_by: string[];
  price: { input_per_1k: string; output_per_1k: string; price_unit?: string; price_per_unit?: string } | null;
}

interface SupplierKey {
  id: string;
  label: string;
  provider: string;
  status: "active" | "disabled";
  models: SupplierModel[];
}

interface Supplier {
  id: string;
  name: string;
  enabled: boolean;
  amount: number | null;
  currency: "TWD" | "USD";
  start_date: string | null;
  end_date: string | null;
  points_per_usd: number | null;
  twd_per_point: number | null;
  amount_usd: number | null;
  spent_usd: number;
  percent: number | null;
  runs_out_on: string | null;
  credentials: SupplierKey[];
}

const useSuppliers = () =>
  useQuery<Supplier[], ApiError>({
    queryKey: ["admin", "suppliers"],
    queryFn: () => api<Supplier[]>("/admin/suppliers"),
  });

/** Everything that a supplier's price or keys show up in. */
function useChange<T>(done: string, request: (v: T) => Promise<unknown>, after?: () => void) {
  const qc = useQueryClient();
  const { toast } = useToast();
  return useMutation<unknown, ApiError, T>({
    mutationFn: request,
    onSuccess: () => {
      toast({ title: done });
      void qc.invalidateQueries({ queryKey: ["admin"] });
      after?.();
    },
    onError: (e) => toast({ title: "沒有變更", description: e.message, variant: "destructive" }),
  });
}

const send = (path: string, method: string, body?: unknown) =>
  api(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });

function EditDialog({ s, close }: { s: Supplier; close: () => void }) {
  const text = (n: number | null) => (n === null ? "" : String(n));
  const [f, setF] = React.useState({
    name: s.name,
    amount: text(s.amount),
    currency: s.currency,
    start: s.start_date ?? "",
    end: s.end_date ?? "",
    enabled: s.enabled,
    points: s.points_per_usd !== null,
    perUsd: text(s.points_per_usd),
    perPoint: text(s.twd_per_point),
  });
  const set = (patch: Partial<typeof f>) => setF((x) => ({ ...x, ...patch }));
  const num = (v: string) => (v.trim() === "" ? null : Number(v));
  const fine = (v: string) => v.trim() === "" || Number(v) > 0;
  const ok = f.name.trim() !== "" && fine(f.amount) && (!f.points || (Number(f.perUsd) > 0 && fine(f.perPoint)));
  const save = useChange<void>(
    "已儲存",
    () =>
      send(`/admin/suppliers/${s.id}`, "PATCH", {
        name: f.name.trim(),
        amount: num(f.amount),
        currency: f.currency,
        start_date: f.start || null,
        end_date: f.end || null,
        enabled: f.enabled,
        points_per_usd: f.points ? num(f.perUsd) : null,
        twd_per_point: f.points ? num(f.perPoint) : null,
      }),
    close,
  );
  const field = (id: string, name: string, value: string, change: (v: string) => void, type = "text") => (
    <div className="space-y-1">
      <Label htmlFor={`s-${id}`}>{name}</Label>
      <Input id={`s-${id}`} type={type} value={value} onChange={(e) => change(e.target.value)} />
    </div>
  );
  return (
    <Dialog open onOpenChange={(open) => !open && close()}>
      <DialogContent className="max-h-[85vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{s.name}</DialogTitle>
          <DialogDescription>一個供應商代表一筆採購。</DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          {field("name", "名稱", f.name, (name) => set({ name }))}
          <div className="grid gap-3 sm:grid-cols-2">
            {field("amount", "金額（空白＝不追蹤）", f.amount, (amount) => set({ amount }))}
            <div className="space-y-1">
              <Label htmlFor="s-currency">幣別</Label>
              <select
                id="s-currency"
                className="h-10 w-full rounded-md border border-input bg-background px-3 text-sm"
                value={f.currency}
                onChange={(e) => set({ currency: e.target.value as Supplier["currency"] })}
              >
                <option value="TWD">台幣</option>
                <option value="USD">美元</option>
              </select>
            </div>
            {field("start", "開始日", f.start, (start) => set({ start }), "date")}
            {field("end", "到期日", f.end, (end) => set({ end }), "date")}
          </div>
          <div className="flex items-start gap-2">
            <Switch id="s-enabled" checked={f.enabled} onCheckedChange={(enabled) => set({ enabled })} />
            <div>
              <Label htmlFor="s-enabled">啟用</Label>
              <p className="text-xs text-muted-foreground">啟用後金額與起訖日會算進年度預算，模型也可以切換過來。</p>
            </div>
          </div>
          <div className="space-y-3 rounded-md border p-3">
            <div className="flex items-start gap-2">
              <Switch id="s-points" checked={f.points} onCheckedChange={(points) => set({ points })} />
              <div>
                <Label htmlFor="s-points">用點數計價</Label>
                <p className="text-xs text-muted-foreground">關閉時照公開的美元定價計算。</p>
              </div>
            </div>
            {f.points && (
              <div className="grid gap-3 sm:grid-cols-2">
                {field("per-usd", "官方 1 美元收幾點", f.perUsd, (perUsd) => set({ perUsd }))}
                {field("per-point", "1 點等於多少台幣", f.perPoint, (perPoint) => set({ perPoint }))}
              </div>
            )}
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={close}>
            取消
          </Button>
          <Button disabled={!ok || save.isPending} onClick={() => save.mutate()}>
            儲存
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function AddModelDialog({ credential, close }: { credential: SupplierKey; close: () => void }) {
  const [name, setName] = React.useState("");
  const list = useQuery<{ names: string[] | null }, ApiError>({
    queryKey: ["admin", "supplier-models", credential.id],
    queryFn: () => api(`/admin/supplier-models/available?credential_id=${credential.id}`),
    retry: false,
  });
  const add = useChange<void>(
    "已加入",
    () => send("/admin/supplier-models", "POST", { credential_id: credential.id, name: name.trim() }),
    close,
  );
  const have = new Set(credential.models.map((m) => m.name));
  const offered = (list.data?.names ?? []).filter((n) => !have.has(n));
  return (
    <Dialog open onOpenChange={(open) => !open && close()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>加入模型</DialogTitle>
          <DialogDescription>
            填供應商那邊的名稱{credential.provider === "azure" ? "（Azure 的部署名稱）" : ""}。加入後不會馬上對外開放。
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-2">
          <Label htmlFor="m-name">模型名稱</Label>
          <Input id="m-name" list="m-offered" value={name} onChange={(e) => setName(e.target.value)} />
          <datalist id="m-offered">
            {offered.map((n) => (
              <option key={n} value={n} />
            ))}
          </datalist>
          {offered.length > 0 && offered.length <= 30 && (
            <div className="flex flex-wrap gap-2">
              {offered.map((n) => (
                <Button key={n} type="button" size="sm" variant="outline" onClick={() => setName(n)}>
                  {n}
                </Button>
              ))}
            </div>
          )}
          {list.error && <p className="text-xs text-muted-foreground">{list.error.message}</p>}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={close}>
            取消
          </Button>
          <Button disabled={!name.trim() || add.isPending} onClick={() => add.mutate()}>
            {add.isPending ? "加入中…" : "加入"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function KeyModels({ credential }: { credential: SupplierKey }) {
  const { format } = useMoney();
  const [adding, setAdding] = React.useState(false);
  const remove = useChange<string>("已移除", (id) => send(`/admin/supplier-models/${id}`, "DELETE"));
  return (
    <div className="rounded-md border p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-sm font-medium">
          {credential.label}
          {credential.status === "disabled" && (
            <Badge variant="secondary" className="ml-2">
              已停用
            </Badge>
          )}
        </div>
        {credential.status === "active" && (
          <Button size="sm" variant="outline" onClick={() => setAdding(true)}>
            加入模型
          </Button>
        )}
      </div>
      <ul className="mt-2 divide-y text-sm">
        {credential.models.length === 0 && <li className="text-muted-foreground">還沒有加入模型。</li>}
        {credential.models.map((m) => (
          <li key={m.id} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 py-2">
            <span className="break-all font-mono text-xs">{m.name}</span>
            <span className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
              <span className="tabular-nums">
                {m.price === null
                  ? "價格還沒填完整"
                  : m.price.price_unit
                    ? `每單位 ${format(Number(m.price.price_per_unit), { exact: true })}`
                    : `輸入 ${format(Number(m.price.input_per_1k) * 1000, { exact: true })}・輸出 ${format(Number(m.price.output_per_1k) * 1000, { exact: true })}／100 萬 token`}
              </span>
              {m.used_by.length > 0 ? (
                <Badge variant="secondary">{m.used_by.join("、")} 使用中</Badge>
              ) : (
                <Button
                  size="sm"
                  variant="ghost"
                  aria-label={`移除 ${m.name}`}
                  disabled={remove.isPending}
                  onClick={() => remove.mutate(m.id)}
                >
                  移除
                </Button>
              )}
            </span>
          </li>
        ))}
      </ul>
      {adding && <AddModelDialog credential={credential} close={() => setAdding(false)} />}
    </div>
  );
}

function SupplierCard({ s }: { s: Supplier }) {
  const { format } = useMoney();
  const [editing, setEditing] = React.useState(false);
  const remove = useChange<void>("已移除", () => send(`/admin/suppliers/${s.id}`, "DELETE"));
  const left = s.amount_usd === null ? null : Math.max(s.amount_usd - s.spent_usd, 0);
  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-center justify-between gap-2 space-y-0 pb-3">
        <CardTitle className="flex flex-wrap items-center gap-2 text-lg">
          {s.name}
          {!s.enabled && <Badge variant="secondary">未啟用</Badge>}
        </CardTitle>
        <div className="flex gap-2">
          {s.credentials.length === 0 && (
            <Button size="sm" variant="ghost" disabled={remove.isPending} onClick={() => remove.mutate()}>
              移除
            </Button>
          )}
          <Button size="sm" variant="outline" onClick={() => setEditing(true)}>
            金額與計價
          </Button>
        </div>
      </CardHeader>
      <CardContent className="space-y-3">
        {left === null ? (
          <p className="text-sm text-muted-foreground">已用 {format(s.spent_usd)}。還沒填金額，所以看不到剩多少。</p>
        ) : (
          <div className="space-y-1">
            <Progress value={Math.min(s.percent ?? 0, 100)} aria-label={`${s.name} 已用 ${s.percent}%`} />
            <div className="flex flex-wrap justify-between gap-2 text-sm">
              <span>
                已用 {format(s.spent_usd)}（{s.percent}%）・剩 {format(left)}
              </span>
              <span className="text-muted-foreground">
                {s.runs_out_on ? `照最近的速度，${s.runs_out_on} 用完` : ""}
                {s.end_date ? `${s.runs_out_on ? "・" : ""}${s.end_date} 到期` : ""}
              </span>
            </div>
          </div>
        )}
        {s.points_per_usd !== null && s.twd_per_point === null && (
          <p className="text-sm text-amber-700">還沒填 1 點等於多少台幣，模型暫時不能切換過來。</p>
        )}
        {s.credentials.map((c) => (
          <KeyModels key={c.id} credential={c} />
        ))}
      </CardContent>
      {editing && <EditDialog s={s} close={() => setEditing(false)} />}
    </Card>
  );
}

/** The annual budget is what the enabled suppliers were paid, nothing else. */
function Total({ all }: { all: Supplier[] }) {
  const { format } = useMoney();
  const enabled = all.filter((s) => s.enabled);
  const counted = enabled.filter((s) => s.amount_usd !== null);
  const missing = enabled.filter((s) => s.amount_usd === null);
  const starts = counted.flatMap((s) => s.start_date ?? []).sort();
  const ends = counted.flatMap((s) => s.end_date ?? []).sort();
  return (
    <Card>
      <CardContent className="space-y-1 pt-6">
        <div className="text-sm text-muted-foreground">年度預算</div>
        <div className="text-2xl font-bold tabular-nums">
          {counted.length > 0 ? format(counted.reduce((n, s) => n + s.amount_usd!, 0)) : "還沒有填金額"}
        </div>
        {counted.length > 0 && (
          <p className="text-sm text-muted-foreground">
            由 {counted.map((s) => s.name).join("＋")} 的金額加總
            {starts.length > 0 && ends.length > 0 && `，${starts[0]} 到 ${ends[ends.length - 1]}`}
            。怎麼分給每個人，到
            <Link to="/admin/observability/budget" className="mx-1 underline">
              額度
            </Link>
            設定。
          </p>
        )}
        {missing.length > 0 && (
          <p className="text-sm text-amber-700">
            {missing.map((s) => s.name).join("、")} 已啟用但沒填金額，沒有算進年度預算。
          </p>
        )}
      </CardContent>
    </Card>
  );
}

export function Suppliers() {
  const q = useSuppliers();
  const [name, setName] = React.useState("");
  const add = useChange<void>("已新增供應商", () => send("/admin/suppliers", "POST", { name: name.trim() }), () => setName(""));
  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-2xl font-bold">供應商</h1>
          <p className="text-sm text-muted-foreground">
            這裡管向誰買、花多少錢、有哪些模型。對外的模型要接到哪一家，到
            <Link to="/admin/model" className="mx-1 underline">
              模型
            </Link>
            設定。各模型的官方價格在
            <Link to="/admin/model/prices" className="mx-1 underline">
              定價
            </Link>
            。
          </p>
        </div>
      </div>
      {q.error && <p className="text-sm text-destructive">{q.error.message}</p>}
      {Array.isArray(q.data) && q.data.length > 0 && <Total all={q.data} />}
      {Array.isArray(q.data) && q.data.map((s) => <SupplierCard key={s.id} s={s} />)}
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) add.mutate();
        }}
      >
        <div className="space-y-1">
          <Label htmlFor="new-supplier">新增供應商</Label>
          <Input id="new-supplier" placeholder="名稱" value={name} onChange={(e) => setName(e.target.value)} />
        </div>
        <Button type="submit" variant="outline" disabled={!name.trim() || add.isPending}>
          新增供應商
        </Button>
      </form>
    </section>
  );
}

/** Which purchase a key belongs to. */
export function KeySupplier({ credentialId, supplierId }: { credentialId: string; supplierId?: string | null }) {
  const suppliers = useSuppliers().data;
  const move = useChange<string>("已移動", (to) =>
    send(`/admin/suppliers/${to}/keys`, "POST", { credential_id: credentialId }),
  );
  if (!Array.isArray(suppliers) || suppliers.length === 0) return <>—</>;
  return (
    <select
      aria-label="屬於哪個供應商"
      className="h-9 max-w-[10rem] rounded-md border border-input bg-background px-2 text-sm"
      value={supplierId ?? ""}
      disabled={move.isPending}
      onChange={(e) => move.mutate(e.target.value)}
    >
      {!supplierId && <option value="">未指定</option>}
      {suppliers.map((s) => (
        <option key={s.id} value={s.id}>
          {s.name}
        </option>
      ))}
    </select>
  );
}
