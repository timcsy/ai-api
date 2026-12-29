import { expect, it } from "vitest";

const files = import.meta.glob<string>("../**/*.{ts,tsx}", { query: "?raw", import: "default", eager: true });
const source = (path: string) => files[`../${path}.tsx`] ?? files[`../${path}.ts`];

/** Files a member page pulls in, following "@/…" imports from non-admin routes. */
function memberFiles(): string[] {
  const seen = new Set<string>();
  const todo = Object.keys(files)
    .map((f) => f.replace("../", "").replace(/\.tsx?$/, ""))
    .filter((f) => f.startsWith("routes/") && !f.startsWith("routes/admin/"));
  todo.push("components/app-shell");
  while (todo.length) {
    const f = todo.pop()!;
    if (seen.has(f)) continue;
    const src = source(f);
    if (src === undefined) continue;
    seen.add(f);
    for (const m of src.matchAll(/from "@\/([^"]+)"/g)) todo.push(m[1]!);
  }
  return [...seen];
}

// Text only admins see, although members download the file.
const ADMIN_TEXT = ["lib/admin-sections", "lib/status-label", "components/admin-nav"];

it("member screens never use internal or school-only words", () => {
  const pages = memberFiles();
  expect(pages).toContain("components/spending-card");
  const found = pages
    .filter((f) => !ADMIN_TEXT.includes(f))
    .flatMap((f) =>
      source(f)!
        .replace(/\/\*[\s\S]*?\*\//g, "")
        .replace(/^\s*\/\/.*$/gm, "")
        .split("\n")
        .filter((l) => /分配|配額|憑證|領取|全校|學生|老師/.test(l))
        .map((l) => `${f}: ${l.trim()}`),
    );
  expect(found).toEqual([]);
});
