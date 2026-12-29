/** What a key is for and how long it lasts, in one line. */
export function keyLifetime(key: { kind?: string | null; expires_at?: string | null }): string {
  if (key.kind === "public_device") {
    const until = key.expires_at ? new Date(key.expires_at).toLocaleString("zh-TW") : "";
    return `公用電腦・到 ${until}`;
  }
  if (key.kind === "own_device") return "自己的電腦・90 天沒用才停用";
  if (key.kind === "program") return "程式・不會自動停用";
  return "較早建立的金鑰";
}
