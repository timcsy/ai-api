import * as React from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { useToast } from "@/components/ui/use-toast";
import { ApiError, api } from "@/lib/api-client";
import type { ModelRole } from "@/lib/model-roles";

type Choice = ModelRole | "none";

const CHOICES: { value: Choice; label: string }[] = [
  { value: "everyday", label: "主力 — 便宜，日常工作用" },
  { value: "advanced", label: "進階 — 較貴，重要或複雜的工作用" },
  { value: "none", label: "未分類 — 先當成進階" },
];

/** Spec 058 admin card: classify a model, optionally make it the new-install default. */
export function ModelRoleCard(props: {
  slug: string;
  role: ModelRole | null;
  isInstallDefault: boolean;
}) {
  const { toast } = useToast();
  const qc = useQueryClient();
  const [choice, setChoice] = React.useState<Choice>(props.role ?? "none");
  const [asDefault, setAsDefault] = React.useState(props.isInstallDefault);

  const save = useMutation<unknown, ApiError, void>({
    mutationFn: () =>
      api(`/admin/catalog/models/${props.slug}/role`, {
        method: "PATCH",
        body: JSON.stringify({
          role: choice === "none" ? null : choice,
          install_default: choice === "everyday" && asDefault,
        }),
      }),
    onSuccess: () => {
      toast({ title: "模型角色已更新" });
      void qc.invalidateQueries({ queryKey: ["admin", "catalog-models-admin"] });
      void qc.invalidateQueries({ queryKey: ["catalog", "model-roles"] });
    },
    onError: (e) => toast({ title: "更新失敗", description: e.message, variant: "destructive" }),
  });

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-lg">模型角色</CardTitle>
        <CardDescription>
          設定後，成員會看到「主力／進階」和大約的花費倍數。至少要有一個主力模型才會顯示。不會限制任何人使用。
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <RadioGroup value={choice} onValueChange={(v) => setChoice(v as Choice)} aria-label="模型角色">
          {CHOICES.map((c) => (
            <div key={c.value} className="flex items-center gap-2">
              <RadioGroupItem id={`role-${c.value}`} value={c.value} />
              <Label htmlFor={`role-${c.value}`} className="font-normal text-sm">
                {c.label}
              </Label>
            </div>
          ))}
        </RadioGroup>
        <div className="flex items-center gap-2">
          <Checkbox
            id="install-default"
            checked={choice === "everyday" && asDefault}
            disabled={choice !== "everyday"}
            onCheckedChange={(v) => setAsDefault(v === true)}
          />
          <Label htmlFor="install-default" className="font-normal text-sm">
            新安裝的 Codex 預設用這個模型（全系統只有一個，會取代原本的）
          </Label>
        </div>
        <Button onClick={() => save.mutate()} disabled={save.isPending}>
          {save.isPending ? "儲存中…" : "儲存"}
        </Button>
      </CardContent>
    </Card>
  );
}
