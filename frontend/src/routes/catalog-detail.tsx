import { useQuery } from "@tanstack/react-query";
import { Link, useLocation } from "react-router-dom";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { ModelRoleBadge, ModelRoleHint } from "@/components/model-role-badge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ApiUsageExample } from "@/components/api-usage-example";
import { ApiError, api } from "@/lib/api-client";
import { facetHint, facetLabel } from "@/lib/catalog-labels";
import { useMyModels } from "@/lib/my-models";
import { per1kToPer1m } from "@/lib/price-format";
import { familyLabel } from "@/lib/status-label";

interface ModelDetail {
  slug: string;
  display_name: string;
  family: string;
  description: string;
  modality_input: string[];
  modality_output: string[];
  capabilities: string[];
  responses_support?: {
    state: "available" | "unavailable" | "unknown";
    source: "tested" | "manual" | null;
  };
  kind?:
    | "chat" | "embedding" | "tts" | "image" | "stt" | "ocr" | "rerank"
    | "moderation" | "search" | "image_edit" | "unknown";
  context_window: number;
  cost_tier: string;
  recommended_for: string[];
  tags: string[];
  official_doc_url: string | null;
  status: string;
  deprecation_note: string | null;
  example_request: { curl?: string; body?: unknown; [k: string]: unknown };
  price: {
    input_per_1k: string;
    output_per_1k: string;
    cached_input_per_1k?: string;
    price_unit?: string;
    price_per_unit?: string;
  } | null;
}

// Phase 29②/③: non-token billing unit labels (for the price card).
const UNIT_LABEL: Record<string, string> = {
  page: "每頁", query: "每查詢", character: "每字元", image: "每張", second: "每秒",
};

export function CatalogDetailPage() {
  // /catalog/* — splat captures everything after /catalog/
  const location = useLocation();
  const slug = location.pathname.replace(/^\/catalog\//, "");

  const query = useQuery<ModelDetail, ApiError>({
    queryKey: ["catalog", "model", slug],
    queryFn: () => api<ModelDetail>(`/catalog/models/${slug}`),
    enabled: !!slug,
  });

  const myModels = useMyModels();
  const mine = myModels.data?.find((x) => x.slug === slug);

  if (query.error?.status === 404) {
    return (
      <div className="container mx-auto py-10 max-w-md text-center space-y-4">
        <h1 className="text-xl font-semibold">找不到模型「{slug}」</h1>
        <Button asChild variant="outline">
          <Link to="/catalog">回目錄</Link>
        </Button>
      </div>
    );
  }

  if (query.isLoading) {
    return <div className="container mx-auto py-10 text-muted-foreground">載入中…</div>;
  }

  if (!query.data) {
    return null;
  }

  const m = query.data;

  return (
    <div className="container mx-auto py-8 max-w-4xl space-y-6">
      <Link to="/catalog" className="text-sm text-muted-foreground hover:underline">
        ← 回目錄
      </Link>

      {m.status === "deprecated" && (
        <Alert variant="destructive">
          <AlertTitle>此模型已停用</AlertTitle>
          <AlertDescription>{m.deprecation_note}</AlertDescription>
        </Alert>
      )}

      <section className="space-y-2">
        <h1 className="text-3xl font-bold">{m.display_name}</h1>
        <p className="text-muted-foreground font-mono text-sm break-all">{m.slug}</p>
        <div className="flex flex-wrap gap-2 mt-2">
          <ModelRoleBadge slug={m.slug} />
          <Badge>成本：{facetLabel(m.cost_tier)}</Badge>
          <Badge variant="secondary">{familyLabel(m.family)}</Badge>
          <Badge variant="outline">上下文 {m.context_window.toLocaleString()} tokens</Badge>
          {m.capabilities.map((c) => {
            if (c === "responses") {
              const src = m.responses_support?.source;
              const srcLabel = src === "tested" ? "實測" : src === "manual" ? "手動" : null;
              return (
                <Badge key={c} variant="outline" title={facetHint(c)} className="cursor-help">
                  {facetLabel(c)}
                  {srcLabel ? `・${srcLabel}` : ""}
                </Badge>
              );
            }
            return (
              <Badge key={c} variant="outline" title={facetHint(c)} className="cursor-help">
                {facetLabel(c)}
              </Badge>
            );
          })}
        </div>
        <ModelRoleHint />
      </section>

      {mine ? (
        <Card className="border-primary/40">
          <CardContent className="flex flex-wrap items-center justify-between gap-3 py-4">
            <div className="min-w-0 text-sm">
              <span className="font-medium">你可以直接使用這個模型</span>
              <p className="mt-1 text-xs text-muted-foreground">不用領取，你的任何一把金鑰都能呼叫。</p>
            </div>
            <Button asChild variant="outline" size="sm" className="shrink-0">
              {mine.allocation_id ? (
                <Link to={`/dashboard/allocations/${mine.allocation_id}`}>查看用量 →</Link>
              ) : (
                <Link to="/keys">我的金鑰 →</Link>
              )}
            </Button>
          </CardContent>
        </Card>
      ) : myModels.isSuccess ? (
        <Card>
          <CardContent className="py-4 text-sm">
            <span className="font-medium">這個模型目前沒有開放給你</span>
            <p className="mt-1 text-xs text-muted-foreground">需要使用的話，請聯絡管理員。</p>
          </CardContent>
        </Card>
      ) : null}

      <Card>
        <CardHeader>
          <CardTitle className="text-lg">價格</CardTitle>
          <CardDescription>
            {m.price?.price_unit
              ? "USD / 計量單位（計費以呼叫當時的價目計算）"
              : "USD / 1M tokens（計費以呼叫當時的價目計算）"}
          </CardDescription>
        </CardHeader>
        <CardContent>
          {m.price?.price_unit && m.price.price_per_unit ? (
            <div className="text-sm">
              <div className="text-xs text-muted-foreground">{UNIT_LABEL[m.price.price_unit] ?? m.price.price_unit}</div>
              <div className="font-mono text-lg tabular-nums">${m.price.price_per_unit}</div>
            </div>
          ) : m.price ? (
            <div className="flex flex-wrap gap-x-8 gap-y-3 text-sm">
              <div>
                <div className="text-xs text-muted-foreground">輸入</div>
                <div className="font-mono text-lg tabular-nums">${per1kToPer1m(m.price.input_per_1k)}</div>
              </div>
              <div>
                <div className="text-xs text-muted-foreground">輸出</div>
                <div className="font-mono text-lg tabular-nums">${per1kToPer1m(m.price.output_per_1k)}</div>
              </div>
              {m.price.cached_input_per_1k && (
                <div>
                  <div className="text-xs text-muted-foreground">快取輸入</div>
                  <div className="font-mono text-lg tabular-nums">${per1kToPer1m(m.price.cached_input_per_1k)}</div>
                </div>
              )}
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">未定價（此模型的用量成本目前會算成 0）</p>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-lg">說明</CardTitle>
        </CardHeader>
        <CardContent>
          <p className="whitespace-pre-line text-sm">{m.description}</p>
        </CardContent>
      </Card>

      <ApiUsageExample
        model={m.slug}
        supportsResponses={m.capabilities.includes("responses")}
        isEmbedding={m.kind === "embedding"}
        isOcr={m.kind === "ocr"}
        kind={m.kind}
      />
      <p className="text-sm text-muted-foreground">
        想接 Codex 等工具？<Link to="/apps" className="underline underline-offset-4">看應用 →</Link>
      </p>

      {m.official_doc_url && (
        <p className="text-sm">
          <a
            href={m.official_doc_url}
            target="_blank"
            rel="noopener noreferrer"
            className="text-primary underline"
          >
            官方文件 →
          </a>
        </p>
      )}

    </div>
  );
}
