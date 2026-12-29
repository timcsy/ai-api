import * as React from "react";
import { useMutation } from "@tanstack/react-query";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { ApiError, api } from "@/lib/api-client";
import { type Conditions, describeConditions, useGroups, useWriter } from "@/lib/groups";

export interface RuleDraft {
  name: string;
  conditions: Conditions;
  group_ids: string[];
  description: string;
}

/** Plain words → drafts. Each still goes through the form, its preview and Save. */
export function DescribeRules({ onPick }: { onPick: (d: RuleDraft) => void }) {
  const [text, setText] = React.useState("");
  const writer = useWriter();
  const names = new Map((useGroups().data ?? []).map((g) => [g.id, g.name]));
  const ask = useMutation<{ rules: Omit<RuleDraft, "description">[]; questions: string[] }, ApiError>({
    mutationFn: () =>
      api("/admin/join-rules/draft", { method: "POST", body: JSON.stringify({ description: text.trim() }) }),
  });
  if (!writer.data) return null;
  const { model } = writer.data;

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-lg">用說的建立規則</CardTitle>
        <CardDescription>
          {model
            ? `由 ${model} 轉成固定規則，你確認後才生效。只會送出這段描述和群組名稱，費用記在你的用量。`
            : "要先到「模型」設定新安裝預設的主力模型才能使用。也可以按「新增規則」手動填寫。"}
        </CardDescription>
      </CardHeader>
      {model && (
        <CardContent className="space-y-3">
          <Label htmlFor="describe" className="sr-only">
            描述規則
          </Label>
          <Textarea
            id="describe"
            maxLength={1000}
            placeholder="例如：帳號是 s 加數字的人加入「學員」，用 example.org 信箱登入的人加入「工作人員」。"
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
          <Button disabled={text.trim().length < 2 || ask.isPending} onClick={() => ask.mutate()}>
            {ask.isPending ? "產生中，約需十幾秒…" : "產生規則"}
          </Button>
          {ask.error && <p className="text-sm text-destructive">{ask.error.message}</p>}
          {ask.data && !ask.isPending && (
            <div aria-live="polite" className="space-y-3 text-sm">
              {ask.data.questions.length > 0 && (
                <div className="rounded-md border border-amber-500 p-3">
                  <p className="font-medium">還需要你說明，補進上面的描述後再產生一次：</p>
                  <ul className="mt-1 list-disc space-y-1 pl-5">
                    {ask.data.questions.map((q, i) => (
                      <li key={i} className="break-words">
                        {q}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {ask.data.rules.map((r, i) => (
                <div key={i} className="space-y-2 rounded-md border p-3">
                  <p className="break-words font-medium">{r.name}</p>
                  <p className="break-words">{describeConditions(r.conditions)}</p>
                  <p className="break-words text-muted-foreground">
                    加入：{r.group_ids.map((g) => names.get(g) ?? "…").join("、") || "還沒選群組"}
                  </p>
                  <Button size="sm" variant="outline" onClick={() => onPick({ ...r, description: text.trim() })}>
                    看影響誰，再儲存
                  </Button>
                </div>
              ))}
              {ask.data.rules.length === 0 && ask.data.questions.length === 0 && <p>沒有產生任何規則，請換個說法。</p>}
            </div>
          )}
        </CardContent>
      )}
    </Card>
  );
}
