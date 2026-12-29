import * as React from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { useToast } from "@/components/ui/use-toast";
import { ApiError, api } from "@/lib/api-client";

interface DeviceRequest {
  user_code: string;
  device_label: string | null;
  status: string;
  created_at: string;
  expires_at: string;
  suggested_computer?: Computer;
}

type Computer = "public" | "own";

const COMPUTERS: { value: Computer; title: string; note: string }[] = [
  { value: "public", title: "公用電腦", note: "別人也會用的電腦。12 小時後自動登出，下次使用再登入一次。" },
  { value: "own", title: "自己的電腦", note: "只有你會用。會一直保持登入，連續 90 天沒用會寄信提醒你。" },
];

/**
 * Phase 19 device-flow authorization page (`/device`). The Codex install script
 * shows the member a `user_code`; here (already logged in) they confirm it, say
 * whose computer it is, and approve — which mints a per-device
 * credential the script then fetches. No token is ever copy-pasted.
 */
export function DeviceAuthorizePage() {
  const [params] = useSearchParams();
  const { toast } = useToast();
  const [code, setCode] = React.useState(params.get("code") ?? "");
  const [submittedCode, setSubmittedCode] = React.useState(params.get("code") ?? "");
  // null = not touched yet → follow the server's suggestion.
  const [chosen, setChosen] = React.useState<Computer | null>(null);
  const [done, setDone] = React.useState<"approved" | "denied" | null>(null);

  const reqQuery = useQuery<DeviceRequest, ApiError>({
    queryKey: ["me", "device", submittedCode],
    queryFn: () => api<DeviceRequest>(`/me/device/${encodeURIComponent(submittedCode)}`),
    enabled: !!submittedCode,
    retry: false,
  });

  const computer = chosen ?? reqQuery.data?.suggested_computer ?? "own";

  const approveMut = useMutation({
    mutationFn: () =>
      api(`/me/device/${encodeURIComponent(submittedCode)}/approve`, {
        method: "POST",
        body: JSON.stringify({ computer }),
      }),
    onSuccess: () => {
      setDone("approved");
      toast({ title: "已授權", description: "請回到剛才的安裝畫面，會自動完成" });
    },
    onError: (err: ApiError) =>
      toast({ title: "授權失敗", description: err.message, variant: "destructive" }),
  });

  const denyMut = useMutation({
    mutationFn: () =>
      api(`/me/device/${encodeURIComponent(submittedCode)}/deny`, { method: "POST" }),
    onSuccess: () => {
      setDone("denied");
      toast({ title: "已拒絕此裝置授權" });
    },
    onError: (err: ApiError) =>
      toast({ title: "操作失敗", description: err.message, variant: "destructive" }),
  });

  return (
    <div className="container mx-auto max-w-md py-10">
      <Card>
        <CardHeader>
          <CardTitle>授權安裝 Codex</CardTitle>
          <CardDescription>
            確認代碼和安裝畫面顯示的一樣，再選這是誰的電腦。授權後就能用所有開放給你的模型。
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          {done === "approved" && (
            <Alert>
              <AlertDescription>✓ 已授權，請回到剛才的安裝畫面，會自動完成。</AlertDescription>
            </Alert>
          )}
          {done === "denied" && (
            <Alert variant="destructive">
              <AlertDescription>已拒絕此裝置授權。</AlertDescription>
            </Alert>
          )}

          {!done && (
            <>
              <div className="space-y-2">
                <Label htmlFor="user-code">裝置代碼</Label>
                <div className="flex gap-2">
                  <Input
                    id="user-code"
                    value={code}
                    placeholder="ABCD-EFGH"
                    autoCapitalize="characters"
                    onChange={(e) => setCode(e.target.value.toUpperCase())}
                  />
                  <Button variant="outline" onClick={() => setSubmittedCode(code.trim())}>
                    查詢
                  </Button>
                </div>
              </div>

              {reqQuery.error && (
                <Alert variant="destructive">
                  <AlertDescription>找不到或已過期的代碼，請重新執行一次安裝。</AlertDescription>
                </Alert>
              )}

              {reqQuery.data && (
                <div className="space-y-4">
                  <div className="text-sm text-muted-foreground">
                    裝置：<span className="text-foreground">{reqQuery.data.device_label ?? "未命名裝置"}</span>
                  </div>
                  <fieldset className="space-y-2">
                    <legend className="mb-2 text-sm font-medium">這是誰的電腦？</legend>
                    <RadioGroup value={computer} onValueChange={(v) => setChosen(v as Computer)}>
                      {COMPUTERS.map((c) => (
                        <Label
                          key={c.value}
                          htmlFor={`computer-${c.value}`}
                          className="flex cursor-pointer items-start gap-3 rounded-md border p-3 has-[[data-state=checked]]:border-primary"
                        >
                          <RadioGroupItem id={`computer-${c.value}`} value={c.value} className="mt-0.5" />
                          <span>
                            {c.title}
                            <span className="mt-1 block text-xs font-normal text-muted-foreground">{c.note}</span>
                          </span>
                        </Label>
                      ))}
                    </RadioGroup>
                    {reqQuery.data.suggested_computer === "public" && (
                      <p className="text-xs text-muted-foreground">
                        有其他人在同名的電腦登入過，所以先幫你選了公用電腦。
                      </p>
                    )}
                  </fieldset>
                  <div className="flex gap-2">
                    <Button
                      className="flex-1"
                      disabled={approveMut.isPending}
                      onClick={() => approveMut.mutate()}
                    >
                      {approveMut.isPending ? "授權中…" : "授權這台裝置"}
                    </Button>
                    <Button variant="outline" onClick={() => denyMut.mutate()}>
                      拒絕
                    </Button>
                  </div>
                </div>
              )}
            </>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
