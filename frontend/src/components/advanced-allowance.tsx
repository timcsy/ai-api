import * as React from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useToast } from "@/components/ui/use-toast";
import { ApiError, api } from "@/lib/api-client";

export interface Allowance {
  state: "ample" | "tight" | "saving";
  limit_usd: number;
  used_usd: number;
  topup_max_usd: number;
  topups_left: number;
}

const usd = (n: number) => `$${n.toFixed(2)}`;

/** Spec 060: my advanced-model money this month, and more of it without asking anyone. */
export function AdvancedAllowance({ allowance: a }: { allowance: Allowance }) {
  const qc = useQueryClient();
  const { toast } = useToast();
  const [open, setOpen] = React.useState(false);
  const [amount, setAmount] = React.useState("");
  const [purpose, setPurpose] = React.useState("");
  const n = Number(amount);
  const valid = n > 0 && n <= a.topup_max_usd && purpose.trim().length >= 5;

  const topup = useMutation<Allowance, ApiError, void>({
    mutationFn: () =>
      api("/me/budget/topups", {
        method: "POST",
        body: JSON.stringify({ amount_usd: n, purpose: purpose.trim() }),
      }),
    onSuccess: () => {
      toast({ title: "已加額，立即可用" });
      setOpen(false);
      setAmount("");
      setPurpose("");
      void qc.invalidateQueries({ queryKey: ["me", "spending"] });
    },
    onError: (e) => toast({ title: "無法加額", description: e.message, variant: "destructive" }),
  });

  if (a.state === "saving") {
    return (
      <p className="rounded-md border p-3 text-sm">
        本月預算只夠大家使用主力模型，進階模型暫停到下個月 1 日。主力模型照常可用。
      </p>
    );
  }
  const percent = a.limit_usd > 0 ? Math.min(100, (a.used_usd / a.limit_usd) * 100) : 100;
  return (
    <div className="space-y-2 rounded-md border p-3 text-sm">
      <div className="flex flex-wrap justify-between gap-2">
        <span className="font-medium">進階模型本月額度</span>
        <span className="tabular-nums">
          {usd(a.used_usd)} ／ {usd(a.limit_usd)}
        </span>
      </div>
      <div className="h-1.5 rounded-full bg-muted" aria-hidden>
        <div className="h-full rounded-full bg-primary" style={{ width: `${percent}%` }} />
      </div>
      <p className="text-xs text-muted-foreground">
        主力模型不受這個額度限制。
        {a.state === "tight" && "本月全校用量偏快，額度會依剩餘預算自動調整。"}
      </p>
      {a.topups_left === 0 ? (
        <p className="text-xs text-muted-foreground">本月加額次數已用完，下個月 1 日恢復。</p>
      ) : !open ? (
        <Button size="sm" variant="outline" onClick={() => setOpen(true)}>
          我要加額
        </Button>
      ) : (
        <div className="space-y-3">
          <div className="grid gap-3 sm:grid-cols-[1fr_10rem]">
            <div className="space-y-1">
              <Label htmlFor="topup-purpose">用途（至少 5 個字）</Label>
              <Input id="topup-purpose" maxLength={200} value={purpose} onChange={(e) => setPurpose(e.target.value)} />
            </div>
            <div className="space-y-1">
              <Label htmlFor="topup-amount">金額（最多 {usd(a.topup_max_usd)}）</Label>
              <Input id="topup-amount" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />
            </div>
          </div>
          <p className="text-xs text-muted-foreground">
            送出後立即可用，不需要審核；到月底為止。本月還能加 {a.topups_left} 次。
          </p>
          <div className="flex gap-2">
            <Button size="sm" disabled={!valid || topup.isPending} onClick={() => topup.mutate()}>
              立即加額
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>
              取消
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
