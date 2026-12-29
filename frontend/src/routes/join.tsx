import * as React from "react";
import { useMutation } from "@tanstack/react-query";
import { Link, useLocation, useNavigate } from "react-router-dom";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useAuth } from "@/contexts/auth";
import { ApiError, api } from "@/lib/api-client";
import { copyToClipboard } from "@/lib/clipboard";
import { groupPeriod } from "@/lib/groups";
import { codeFromHash } from "@/lib/my-groups";

interface Found {
  group: string;
  note: string | null;
  starts_at: string | null;
  ends_at: string | null;
  new_accounts: boolean;
}

const post = <T,>(path: string, body: unknown) => api<T>(path, { method: "POST", body: JSON.stringify(body) });

/** Spec 063: code → name and password → start. No email anywhere. */
export function JoinPage() {
  const { status, member, logout, refresh } = useAuth();
  const navigate = useNavigate();
  const [code, setCode] = React.useState(codeFromHash(useLocation().hash));
  const [name, setName] = React.useState("");
  const [password, setPassword] = React.useState("");
  const [login, setLogin] = React.useState<string | null>(null);
  const signedIn = status === "authenticated";

  const check = useMutation<Found, ApiError, string>({ mutationFn: (c) => post("/auth/join/check", { code: c }) });
  const join = useMutation<{ group: string }, ApiError>({
    mutationFn: () => post("/auth/join", { code }),
    onSuccess: () => navigate("/dashboard"),
  });
  const create = useMutation<{ login_name: string }, ApiError>({
    mutationFn: () => post("/auth/join/account", { code, display_name: name, password }),
    onSuccess: (r) => setLogin(r.login_name),
  });

  // Opened from a link that already has the code: no need to press anything.
  const { mutate: checkNow } = check;
  const [fromLink] = React.useState(code);
  React.useEffect(() => {
    if (fromLink) checkNow(fromLink);
  }, [fromLink, checkNow]);

  const found = check.data;
  const error = check.error ?? join.error ?? create.error;

  if (login) {
    return (
      <Frame title="加入成功">
        <LoginName name={login} />
        <Button
          className="w-full"
          onClick={() => {
            void refresh().then(() => navigate("/start"));
          }}
        >
          我記下來了，開始使用
        </Button>
      </Frame>
    );
  }

  return (
    <Frame title={found ? `加入「${found.group}」` : "用加入碼加入"}>
      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error.message}</AlertDescription>
        </Alert>
      )}

      {!found && (
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            check.mutate(code);
          }}
        >
          <div className="space-y-1.5">
            <Label htmlFor="code">加入碼</Label>
            <Input
              id="code"
              autoComplete="off"
              autoCapitalize="characters"
              spellCheck={false}
              placeholder="ABCDE-23456"
              className="text-center font-mono text-lg uppercase tracking-wider"
              value={code}
              onChange={(e) => setCode(e.target.value)}
            />
          </div>
          <Button type="submit" className="w-full" disabled={!code.trim() || check.isPending}>
            {check.isPending ? "檢查中…" : "下一步"}
          </Button>
        </form>
      )}

      {found && (
        <div className="space-y-1 text-sm text-muted-foreground">
          <p>{groupPeriod(found)}</p>
          {found.note && <p className="whitespace-pre-wrap break-words text-foreground">{found.note}</p>}
        </div>
      )}

      {found && signedIn && (
        <div className="space-y-3">
          <p className="break-words text-sm">
            目前登入的是 <b className="break-all">{member?.display_name || member?.email}</b>。
          </p>
          <Button className="w-full" disabled={join.isPending} onClick={() => join.mutate()}>
            用這個帳號加入
          </Button>
          <Button variant="ghost" className="w-full" onClick={() => void logout()}>
            不是我，登出
          </Button>
        </div>
      )}

      {found && !signedIn && found.new_accounts && (
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            create.mutate();
          }}
        >
          <div className="space-y-1.5">
            <Label htmlFor="name">你的名稱</Label>
            <Input
              id="name"
              autoComplete="off"
              maxLength={64}
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
            <p className="text-xs text-muted-foreground">主辦人會看到這個名稱。</p>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="new-password">自己設定密碼</Label>
            <Input
              id="new-password"
              type="password"
              autoComplete="new-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
            <p className="text-xs text-muted-foreground">至少 10 個字。換電腦時要用它登入。</p>
          </div>
          <Button
            type="submit"
            className="w-full"
            disabled={!name.trim() || password.length < 10 || create.isPending}
          >
            {create.isPending ? "建立中…" : "加入"}
          </Button>
        </form>
      )}

      {found && !signedIn && !found.new_accounts && (
        <p className="text-sm">這個加入碼只給已有帳號的人使用，請先登入。</p>
      )}

      {!signedIn && (
        <p className="text-center text-sm text-muted-foreground">
          已經有帳號？
          <Link
            to={`/login?next=${encodeURIComponent(found ? `/join#${code}` : "/dashboard")}`}
            className="ml-1 text-primary underline"
          >
            登入
          </Link>
        </p>
      )}
    </Frame>
  );
}

/** Shown once, right after joining: without it nobody can come back on another computer. */
function LoginName({ name }: { name: string }) {
  const [copied, setCopied] = React.useState(false);
  return (
    <div className="space-y-2">
      <p className="text-sm">下次登入要用這個登入名稱，加上你剛才設定的密碼：</p>
      <div className="flex items-center justify-between gap-2 rounded-md border bg-muted/50 p-3">
        <span className="min-w-0 break-all font-mono text-lg font-semibold">{name}</span>
        <Button
          size="sm"
          variant="outline"
          onClick={() => {
            void copyToClipboard(name).then(setCopied);
          }}
        >
          {copied ? "已複製" : "複製"}
        </Button>
      </div>
      <p className="text-xs text-muted-foreground">請拍照或抄下來。忘記時可以問主辦人。</p>
    </div>
  );
}

function Frame({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="flex min-h-screen items-center justify-center bg-muted/30 px-4 py-8">
      <Card className="w-full max-w-sm">
        <CardHeader>
          <CardTitle className="break-words">{title}</CardTitle>
          <CardDescription>AI API Manager</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">{children}</CardContent>
      </Card>
    </div>
  );
}
