import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import { SupplierCell } from "@/components/switch-supplier";
import { Alert, AlertDescription } from "@/components/ui/alert";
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
import { useModelSources, type Price, type SourceRow } from "@/lib/model-sources";

interface CatalogModel {
  slug: string;
  display_name: string;
  status: string;
  default_access: string;
  allowed_groups: string[];
  denied_groups: string[];
  role?: "everyday" | "advanced" | null;
  is_install_default?: boolean;
  self_service_enabled?: boolean;
  visibility: { visible_member_count: number; total_active_members: number; provider_has_credential: boolean };
}

const useCatalog = () =>
  useQuery<CatalogModel[], ApiError>({
    queryKey: ["admin", "catalog-models-admin"],
    queryFn: () => api<CatalogModel[]>("/admin/catalog/models"),
  });

function PriceText({ price }: { price: Price | null }) {
  const { format } = useMoney();
  if (!price) {
    return (
      <Link to="/admin/model/prices" className="text-amber-700 underline">
        還沒有定價
      </Link>
    );
  }
  if (price.price_unit) return <>每單位 {format(Number(price.price_per_unit), { exact: true })}</>;
  const each = (v: string) => format(Number(v) * 1000, { exact: true });
  return (
    <>
      輸入 {each(price.input_per_1k)}
      <br />
      輸出 {each(price.output_per_1k)}
    </>
  );
}

function WhoCanUse({ m }: { m: CatalogModel }) {
  const v = m.visibility;
  if (!v.provider_has_credential) return <span className="text-amber-700">沒人能用：金鑰已停用</span>;
  if (v.visible_member_count === 0) return <span className="text-amber-700">沒人能用：還沒開放給任何人</span>;
  if (m.self_service_enabled === false) return <>只有用過的人</>;
  if (v.visible_member_count === v.total_active_members) return <>所有人</>;
  return (
    <>
      {v.visible_member_count} 人（共 {v.total_active_members}）
    </>
  );
}

function ModelRow({ m, source, total }: { m: CatalogModel; source?: SourceRow; total: number }) {
  const { format } = useMoney();
  return (
    <TableRow>
      <TableCell data-label="對外名稱">
        <div className="min-w-0">
          <Link to={`/admin/model/${m.slug}`} className="font-medium hover:underline">
            {m.display_name}
          </Link>
          <div className="break-all font-mono text-xs text-muted-foreground">{m.slug.split("/").pop()}</div>
          {m.role === "everyday" && (
            <Badge variant="secondary" className="mt-1">
              主力{m.is_install_default ? "・新安裝預設" : ""}
            </Badge>
          )}
        </div>
      </TableCell>
      <TableCell data-label="接到">{source ? <SupplierCell row={source} /> : "—"}</TableCell>
      <TableCell className="whitespace-nowrap text-sm tabular-nums" data-label="價格">
        {source ? <PriceText price={source.price} /> : "—"}
      </TableCell>
      <TableCell className="text-right tabular-nums" data-label="近 30 天花費">
        {source ? (
          <div>
            {format(source.spent_30d_usd)}
            {source.spent_30d_usd > 0 && total > 0 && (
              <span className="ml-1 text-xs text-muted-foreground sm:ml-0 sm:block">
                {Math.round((source.spent_30d_usd / total) * 100)}%
              </span>
            )}
          </div>
        ) : (
          "—"
        )}
      </TableCell>
      <TableCell className="text-sm" data-label="誰能用">
        {m.status === "active" ? <WhoCanUse m={m} /> : "沒有對外開放"}
      </TableCell>
    </TableRow>
  );
}

interface Offer {
  id: string;
  name: string;
  supplier: string;
}

function AddDialog({ close }: { close: () => void }) {
  const qc = useQueryClient();
  const { toast } = useToast();
  const [chosen, setChosen] = React.useState<Offer | null>(null);
  const [name, setName] = React.useState("");
  const q = useQuery<
    { name: string; enabled: boolean; credentials: { status: string; models: { id: string; name: string; used_by: string[] }[] }[] }[],
    ApiError
  >({ queryKey: ["admin", "suppliers"], queryFn: () => api("/admin/suppliers") });
  const taken = new Set(useCatalog().data?.map((m) => m.slug.split("/").pop()));
  const offers: Offer[] = (q.data ?? [])
    .filter((s) => s.enabled)
    .flatMap((s) =>
      s.credentials
        .filter((c) => c.status === "active")
        .flatMap((c) => c.models)
        .filter((m) => !taken.has(m.name.toLowerCase()))
        .map((m) => ({ id: m.id, name: m.name, supplier: s.name })),
    );
  const mut = useMutation<{ ok: boolean; message?: string; needs_confirmation?: boolean }, ApiError, boolean>({
    mutationFn: (paid) =>
      api("/admin/model-sources", {
        method: "POST",
        body: JSON.stringify({
          supplier_model_id: chosen!.id,
          display_name: name.trim(),
          acknowledge_billable: paid,
        }),
      }),
    onSuccess: (r) => {
      if (!r.ok) return;
      toast({ title: `${name.trim()} 已對外開放` });
      void qc.invalidateQueries({ queryKey: ["admin"] });
      close();
    },
  });
  const paid = mut.data?.needs_confirmation === true;
  const error = mut.error?.message ?? mut.data?.message;
  return (
    <Dialog open onOpenChange={(open) => !open && !mut.isPending && close()}>
      <DialogContent className="max-h-[85vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>加入對外模型</DialogTitle>
          <DialogDescription>
            從供應商已有、還沒對外開放的模型挑。會先實際呼叫一次，成功後所有人就能使用。
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          {q.isLoading && <p className="text-sm text-muted-foreground">載入中…</p>}
          {q.data && offers.length === 0 && (
            <p className="text-sm">供應商的模型都已經對外開放了。</p>
          )}
          <div className="flex flex-wrap gap-2">
            {offers.map((o) => (
              <Button
                key={o.id}
                size="sm"
                variant={chosen?.id === o.id ? "default" : "outline"}
                aria-pressed={chosen?.id === o.id}
                onClick={() => {
                  setChosen(o);
                  setName(o.name);
                  mut.reset();
                }}
              >
                {o.name}
                <span className="ml-1 opacity-70">{o.supplier}</span>
              </Button>
            ))}
          </div>
          <p className="text-xs text-muted-foreground">
            找不到要的？先到
            <Link to="/admin/providers" className="mx-1 underline">
              供應商
            </Link>
            按「加入模型」。
          </p>
          {chosen && (
            <div className="space-y-1">
              <Label htmlFor="public-name">對外顯示的名稱</Label>
              <Input id="public-name" value={name} onChange={(e) => setName(e.target.value)} />
            </div>
          )}
          {paid && (
            <Alert>
              <AlertDescription>這類模型的測試呼叫會收費（一次）。要繼續嗎？</AlertDescription>
            </Alert>
          )}
          {error && (
            <Alert variant="destructive">
              <AlertDescription className="break-words">沒有加入。原因：{error}</AlertDescription>
            </Alert>
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" disabled={mut.isPending} onClick={close}>
            取消
          </Button>
          <Button disabled={!chosen || !name.trim() || mut.isPending} onClick={() => mut.mutate(paid)}>
            {mut.isPending ? "測試中…" : paid ? "收費測試並開放" : "測試並開放"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** Left: the names we offer. Right: whose model answers, and at what price. */
export function AdminModelPage() {
  const catalog = useCatalog();
  const sources = useModelSources();
  const [adding, setAdding] = React.useState(false);
  const bySlug = new Map((sources.data?.models ?? []).map((r) => [r.slug, r]));
  const spent = (m: CatalogModel) => bySlug.get(m.slug)?.spent_30d_usd ?? -1;
  const models = [...(catalog.data ?? [])].sort((a, b) => spent(b) - spent(a) || a.slug.localeCompare(b.slug));
  const total = (sources.data?.models ?? []).reduce((s, r) => s + r.spent_30d_usd, 0);
  const error = catalog.error ?? sources.error;
  return (
    <div className="container mx-auto max-w-6xl space-y-4 py-8">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold">模型</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            左邊是大家看到的名字，右邊是實際接到哪一家
            <Link to="/admin/providers" className="mx-1 underline">
              供應商
            </Link>
            。換一家時，大家的設定都不用改。
          </p>
        </div>
        <Button onClick={() => setAdding(true)}>加入模型</Button>
      </div>
      {error && (
        <Alert variant="destructive">
          <AlertDescription>無法載入：{error.message}</AlertDescription>
        </Alert>
      )}
      {(catalog.isLoading || sources.isLoading) && <p className="text-muted-foreground">載入中…</p>}
      {catalog.data?.length === 0 && <p className="text-muted-foreground">還沒有對外的模型。按「加入模型」開始。</p>}
      {models.length > 0 && !sources.isLoading && (
        <Table className="responsive-table">
          <TableHeader>
            <TableRow>
              <TableHead>對外名稱</TableHead>
              <TableHead>接到</TableHead>
              <TableHead>價格／100 萬 token</TableHead>
              <TableHead className="text-right">近 30 天花費</TableHead>
              <TableHead>誰能用</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {models.map((m) => (
              <ModelRow key={m.slug} m={m} source={bySlug.get(m.slug)} total={total} />
            ))}
          </TableBody>
        </Table>
      )}
      {adding && <AddDialog close={() => setAdding(false)} />}
    </div>
  );
}
