import * as React from "react";
import { Link, useLocation } from "react-router-dom";

import { ApiEndpointCard } from "@/components/api-endpoint-card";
import { AppCredentialsCard } from "@/components/app-credentials-card";
import { Card, CardContent } from "@/components/ui/card";
import { APPLICATIONS } from "@/lib/applications";

/** Spec 062: pick a tool and follow its steps; keys are managed on the same page. */
export function StartPage() {
  const { hash } = useLocation();
  React.useEffect(() => {
    if (hash === "#keys") document.getElementById("keys")?.scrollIntoView?.();
  }, [hash]);
  return (
    <div className="container mx-auto space-y-8 py-8">
      <section>
        <h1 className="text-3xl font-bold tracking-tight">開始使用</h1>
        <p className="mt-2 text-muted-foreground">選你要用的工具，照步驟做就能開始。</p>
      </section>

      <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {APPLICATIONS.map((app) => (
          <Link key={app.id} to={`/start/${app.id}`} className="block" aria-label={app.name}>
            <Card className="h-full transition-colors hover:bg-accent">
              <CardContent className="flex items-start gap-3 p-4">
                <div className="shrink-0 rounded-md bg-muted p-2 text-foreground">
                  <app.Logo className="h-8 w-8" />
                </div>
                <div className="min-w-0">
                  <div className="font-semibold">{app.name}</div>
                  <p className="text-sm text-muted-foreground">{app.blurb}</p>
                </div>
              </CardContent>
            </Card>
          </Link>
        ))}
      </section>

      <section id="keys" className="scroll-mt-20 space-y-3">
        <h2 className="text-xl font-semibold">我的金鑰</h2>
        <p className="text-sm text-muted-foreground">
          每把金鑰都能用所有開放給你的模型。用 Codex 登入時會自動建立，通常不用自己來。
        </p>
        <AppCredentialsCard />
        <ApiEndpointCard />
      </section>
    </div>
  );
}
