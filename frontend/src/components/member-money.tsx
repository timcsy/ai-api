import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import { Meter } from "@/components/quota-meter";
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
import { useToast } from "@/components/ui/use-toast";
import { useMoney } from "@/contexts/money";
import { useMembersMoney } from "@/lib/admin-money";
import { ApiError, api } from "@/lib/api-client";
import { copyToClipboard } from "@/lib/clipboard";

interface Detail {
  models: { slug: string; name: string; cost_usd: number; percent: number }[];
  sources: { kind: "group" | "personal"; name: string | null; percent: number; expires_on: string | null }[];
  extras: { id: string; amount_usd: number; purpose: string; created_at: string; by_admin: boolean }[];
  exceptions: { id: string; model: string; status: "active" | "paused" | "quarantined"; service: boolean }[];
}

const useDetail = (memberId: string) =>
  useQuery<Detail, ApiError>({
    queryKey: ["admin", "members", memberId, "money"],
    queryFn: () => api(`/admin/members/${memberId}/money`),
  });

/** After it, everything that shows this person's money or models is read again. */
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

function GiveMore({ memberId, base, close }: { memberId: string; base: number; close: () => void }) {
  const { format, currency, fromUsd, toUsd } = useMoney();
  const [amount, setAmount] = React.useState("");
  const [note, setNote] = React.useState("");
  const give = useChange<void>(
    "已多給額度",
    () =>
      api(`/admin/members/${memberId}/extra`, {
        method: "POST",
        body: JSON.stringify({ amount_usd: toUsd(Number(amount)), note: note.trim() }),
      }),
    close,
  );
  return (
    <Dialog open onOpenChange={(open) => !open && close()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>這個月多給一些</DialogTitle>
          <DialogDescription>
            馬上生效，下個月 1 日恢復原本的額度。不影響本人自助加額的次數；年度總額不會變多。
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <div className="space-y-2">
            <Label htmlFor="extra-amount">金額（{currency === "TWD" ? "台幣" : "美元"}）</Label>
            <Input
              id="extra-amount"
              inputMode="decimal"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
            />
            <div className="flex flex-wrap gap-2">
              {[0.5, 1, 2].map((x) => (
                <Button key={x} size="sm" variant="outline" onClick={() => setAmount(String(fromUsd(base * x)))}>
                  {x === 0.5 ? "半個月份" : `${x} 個月份`}（{format(base * x)}）
                </Button>
              ))}
            </div>
          </div>
          <div className="space-y-2">
            <Label htmlFor="extra-note">原因（選填）</Label>
            <Input id="extra-note" maxLength={200} value={note} onChange={(e) => setNote(e.target.value)} />
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={close}>
            取消
          </Button>
          <Button disabled={!(toUsd(Number(amount)) >= 0.01) || give.isPending} onClick={() => give.mutate()}>
            多給
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function MemberMoneyCard({ memberId }: { memberId: string }) {
  const { format } = useMoney();
  const all = useMembersMoney(true).data;
  const detail = useDetail(memberId).data;
  const [giving, setGiving] = React.useState(false);
  const takeBack = useChange<string>("已收回", (id) =>
    api(`/admin/members/${memberId}/extra/${id}`, { method: "DELETE" }),
  );
  if (!all || !detail) return null;
  const m = all.members[memberId];
  const groups = detail.sources.filter((s) => s.kind === "group");
  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-start justify-between gap-2">
          <CardTitle className="text-lg">本月花費與額度</CardTitle>
          {m?.quota_usd != null && (
            <Button size="sm" onClick={() => setGiving(true)}>
              這個月多給一些
            </Button>
          )}
        </div>
      </CardHeader>
      <CardContent className="space-y-5 text-sm">
        {m?.quota_usd != null ? (
          <div className="space-y-1">
            <div className="flex flex-wrap justify-between gap-2">
              <span>
                個人額度用了 {m.percent}%：{format(m.personal_usd)}／{format(m.quota_usd)}
              </span>
              <span className="text-muted-foreground">
                {!all.enforced
                  ? "目前只計算，不會擋人"
                  : (m.percent ?? 0) >= 100
                    ? "已用完，只能用主力模型"
                    : `剩 ${format(m.quota_usd - m.personal_usd)}`}
              </span>
            </div>
            <Meter percent={m.percent ?? 0} label="個人額度已用" />
          </div>
        ) : (
          <p className="text-muted-foreground">
            {all.starts_on ? `個人額度從 ${all.starts_on} 開始計算。` : "這個人沒有個人額度。"}
            本月已花 {format(m?.month_usd ?? 0)}。
          </p>
        )}

        {groups.map((g) => (
          <div key={g.name} className="space-y-1">
            <div>
              群組「{g.name}」的額度用了 {g.percent}%
              {g.expires_on && `，${new Date(g.expires_on).toLocaleDateString("zh-TW")} 結束`}
            </div>
            <Meter percent={g.percent} label={`${g.name} 已用`} />
          </div>
        ))}
        {m && m.group_usd + m.service_usd > 0 && (
          <p className="text-muted-foreground">
            另外不算在個人額度裡：
            {[m.group_usd > 0 && `群組出 ${format(m.group_usd)}`, m.service_usd > 0 && `固定服務用 ${format(m.service_usd)}`]
              .filter(Boolean)
              .join("、")}
            。
          </p>
        )}

        {detail.extras.length > 0 && (
          <div>
            <h3 className="font-medium">這個月多出來的額度</h3>
            <ul className="divide-y">
              {detail.extras.map((t) => (
                <li key={t.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                  <span>
                    {format(t.amount_usd)}・{t.by_admin ? "管理員給的" : "本人自助加額"}
                    {t.purpose && `：${t.purpose}`}
                  </span>
                  {t.by_admin && (
                    <Button size="sm" variant="ghost" disabled={takeBack.isPending} onClick={() => takeBack.mutate(t.id)}>
                      收回
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          </div>
        )}

        {detail.models.length > 0 && (
          <div>
            <h3 className="font-medium">本月用在哪些模型</h3>
            <ul>
              {detail.models.map((x) => (
                <li key={x.slug} className="flex justify-between gap-3 py-1">
                  <Link to={`/admin/model/${x.slug}`} className="min-w-0 truncate hover:underline">
                    {x.name}
                  </Link>
                  <span className="shrink-0 tabular-nums">
                    {format(x.cost_usd)}
                    <span className="ml-2 inline-block w-10 text-right text-muted-foreground">{x.percent}%</span>
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </CardContent>
      {giving && all.base_usd !== null && (
        <GiveMore memberId={memberId} base={all.base_usd} close={() => setGiving(false)} />
      )}
    </Card>
  );
}

function ServiceKey({ memberId, close }: { memberId: string; close: () => void }) {
  const [model, setModel] = React.useState("");
  const [token, setToken] = React.useState<string | null>(null);
  const models = useQuery<{ slug: string; display_name: string }[], ApiError>({
    queryKey: ["admin", "catalog-models-admin"],
    queryFn: () => api("/admin/catalog/models"),
  });
  const create = useChange<void>("已建立", async () => {
    const r = await api<{ token: string }>("/admin/allocations", {
      method: "POST",
      body: JSON.stringify({ member_id: memberId, resource_model: model, is_service_allocation: true }),
    });
    setToken(r.token);
  });
  return (
    <Dialog open onOpenChange={(open) => !open && close()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{token ? "金鑰只顯示這一次" : "給固定服務用的金鑰"}</DialogTitle>
          <DialogDescription>
            {token
              ? "請現在複製並保存，關閉後就看不到了。"
              : "給網站、排程這類一直執行的程式。只能用一個模型，不算在個人額度裡，用量大也不會放慢。"}
          </DialogDescription>
        </DialogHeader>
        {token ? (
          <pre className="break-all rounded bg-muted p-3 text-xs">{token}</pre>
        ) : (
          <div className="space-y-1">
            <Label htmlFor="service-model">模型</Label>
            <select
              id="service-model"
              className="h-10 w-full rounded-md border border-input bg-background px-3 text-sm"
              value={model}
              onChange={(e) => setModel(e.target.value)}
            >
              <option value="">選擇模型</option>
              {models.data?.map((m) => (
                <option key={m.slug} value={m.slug}>
                  {m.display_name}
                </option>
              ))}
            </select>
          </div>
        )}
        <DialogFooter>
          {token ? (
            <>
              <Button variant="outline" onClick={() => void copyToClipboard(token)}>
                複製
              </Button>
              <Button onClick={close}>我已複製</Button>
            </>
          ) : (
            <Button disabled={!model || create.isPending} onClick={() => create.mutate()}>
              建立
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

const WHY = {
  active: "給固定服務用，不算個人額度",
  paused: "已暫停，本人不能用",
  quarantined: "用量暴增時被系統擋下，本人不能用",
} as const;

/** Only what differs from everybody else; for most people there is nothing. */
export function MemberExceptions({ memberId }: { memberId: string }) {
  const detail = useDetail(memberId).data;
  const [adding, setAdding] = React.useState(false);
  const resume = useChange<Detail["exceptions"][number]>("已恢復", (e) =>
    api(`/admin/allocations/${e.id}/${e.status === "paused" ? "resume" : "unquarantine"}`, { method: "POST" }),
  );
  const normal = useChange<string>("已改回一般使用", (id) =>
    api(`/admin/allocations/${id}`, { method: "PATCH", body: JSON.stringify({ is_service_allocation: false }) }),
  );
  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <CardTitle className="text-lg">和其他人不一樣的設定</CardTitle>
            <CardDescription>沒有列出的模型都照一般規則，不用逐一設定。</CardDescription>
          </div>
          <Button size="sm" variant="outline" onClick={() => setAdding(true)}>
            給固定服務用的金鑰
          </Button>
        </div>
      </CardHeader>
      <CardContent>
        {detail?.exceptions.length === 0 && <p className="text-sm text-muted-foreground">沒有。</p>}
        <ul className="divide-y text-sm">
          {detail?.exceptions.map((e) => (
            <li key={e.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <span>
                {e.model}
                <Badge variant={e.status === "active" ? "secondary" : "destructive"} className="ml-2">
                  {WHY[e.status]}
                </Badge>
              </span>
              {e.status === "active" ? (
                <Button size="sm" variant="ghost" disabled={normal.isPending} onClick={() => normal.mutate(e.id)}>
                  改回一般使用
                </Button>
              ) : (
                <Button size="sm" disabled={resume.isPending} onClick={() => resume.mutate(e)}>
                  恢復
                </Button>
              )}
            </li>
          ))}
        </ul>
      </CardContent>
      {adding && <ServiceKey memberId={memberId} close={() => setAdding(false)} />}
    </Card>
  );
}
