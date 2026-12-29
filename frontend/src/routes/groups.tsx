import * as React from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";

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
import { useMoney } from "@/contexts/money";
import { ApiError, api } from "@/lib/api-client";
import { fromLocalInput, groupPeriod } from "@/lib/groups";
import { MY_GROUPS_KEY, type MyGroup, useMyGroups } from "@/lib/my-groups";

/** Groups I run, for people who are not platform admins. */
export function MyGroupsPage() {
  const q = useMyGroups();
  const [opening, setOpening] = React.useState(false);
  const { format } = useMoney();
  const offer = q.data?.can_open ?? null;
  return (
    <div className="container mx-auto max-w-4xl space-y-6 py-8">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h1 className="text-2xl font-bold">我的群組</h1>
          <p className="mt-1 text-sm text-muted-foreground">發加入碼、看用量、管理名單。</p>
        </div>
        {offer && (
          <Button disabled={offer.left === 0} onClick={() => setOpening(true)}>
            開設群組
          </Button>
        )}
      </div>
      {offer && (
        <p className="text-sm text-muted-foreground">
          {offer.left > 0
            ? `還能開 ${offer.left} 個，每個總額度最多 ${format(offer.max_usd)}。`
            : "你開設的群組已達上限，等其中一個結束再開。"}
        </p>
      )}
      {q.error && <p className="text-sm text-destructive">讀不到群組：{q.error.message}</p>}
      {q.isLoading && <p className="text-sm text-muted-foreground">載入中…</p>}
      {q.data?.groups.length === 0 && (
        <p className="rounded-md border p-6 text-center text-sm text-muted-foreground">
          {offer ? "還沒有群組。" : "你目前沒有管理任何群組。"}
        </p>
      )}
      <ul className="space-y-3">
        {q.data?.groups.map((g) => (
          <li key={g.id}>
            <Link to={`/groups/${g.id}`} className="block rounded-md border bg-card p-4 hover:bg-muted/50">
              <div className="flex flex-wrap items-center gap-2">
                <span className="min-w-0 break-words font-medium">{g.name}</span>
                {!g.active && <Badge variant="outline">不在期間內</Badge>}
              </div>
              <p className="mt-1 text-sm text-muted-foreground">{groupPeriod(g)}</p>
            </Link>
          </li>
        ))}
      </ul>
      {opening && offer && <OpenGroup max={offer.max_usd} onClose={() => setOpening(false)} />}
    </div>
  );
}

function OpenGroup({ max, onClose }: { max: number; onClose: () => void }) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const { format, currency, toUsd, fromUsd } = useMoney();
  const [name, setName] = React.useState("");
  const [ends, setEnds] = React.useState("");
  const [total, setTotal] = React.useState(String(Math.floor(fromUsd(max))));
  const usd = Math.min(toUsd(Number(total)), Number(total) <= fromUsd(max) ? max : Infinity);
  const open = useMutation<MyGroup, ApiError>({
    mutationFn: () =>
      api("/me/groups", {
        method: "POST",
        body: JSON.stringify({ name, ends_at: fromLocalInput(ends), total_usd: usd }),
      }),
    onSuccess: (g) => {
      void queryClient.invalidateQueries({ queryKey: MY_GROUPS_KEY });
      navigate(`/groups/${g.id}`);
    },
  });
  const over = usd > max;
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            open.mutate();
          }}
        >
          <DialogHeader>
            <DialogTitle>開設群組</DialogTitle>
            <DialogDescription>結束後，用加入碼建立的帳號會自動停用。</DialogDescription>
          </DialogHeader>
          <div>
            <Label htmlFor="o-name">名稱</Label>
            <Input id="o-name" className="mt-1" maxLength={64} value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          <div>
            <Label htmlFor="o-end">結束時間</Label>
            <Input id="o-end" type="datetime-local" className="mt-1" value={ends} onChange={(e) => setEnds(e.target.value)} />
          </div>
          <div>
            <Label htmlFor="o-total">總額度（{currency === "TWD" ? "台幣" : "美金"}，最多 {format(max)}）</Label>
            <Input id="o-total" inputMode="decimal" className="mt-1" value={total} onChange={(e) => setTotal(e.target.value)} />
          </div>
          {over && <p className="text-sm text-destructive">超過上限。</p>}
          {open.error && (
            <p className="text-sm text-destructive">
              {open.error.code === "name_taken" ? "已經有同名的群組，換一個名稱。" : open.error.message}
            </p>
          )}
          <DialogFooter>
            <Button type="submit" disabled={!name.trim() || !ends || !(usd > 0) || over || open.isPending}>
              開設
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
