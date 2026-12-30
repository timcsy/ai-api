$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force screens, "$HOME/.codex" | Out-Null
$shots = (Resolve-Path screens).Path
@'
import http.server, json
class H(http.server.BaseHTTPRequestHandler):
    def out(s, c, b):
        s.send_response(c); s.end_headers(); s.wfile.write(json.dumps(b).encode())
    def do_GET(s):
        if s.path == "/v1/device/status":
            s.out(200, dict(name="Test", computer="own", expires_at=None, percent=85, headline="本月已用 85%", detail="1 月 1 日重新計算。用完後主力模型照常可用。", slowed=False,
              models=[dict(name="GPT-5.6 Luna", percent=70), dict(name="GPT-6.3 Astra", percent=30)], page="",
              notices=[dict(id="used-80", title="本月額度已用 85%", text="1 月 1 日重新計算。用完後主力模型照常可用。")]))
        elif s.path == "/install/windows": s.out(200, dict(available=True, url="/x", version=1))
        else: s.out(200, dict(data=[]))
    def log_message(s, *a): pass
http.server.ThreadingHTTPServer(("127.0.0.1", 18099), H).serve_forever()
'@ | Set-Content -Encoding utf8 fake.py
$fake = Start-Process python fake.py -PassThru
Set-Content "$HOME/.codex/config.toml" 'base_url = "http://127.0.0.1:18099/v1"'
Set-Content "$HOME/.codex/auth.json" '{"OPENAI_API_KEY":"fake"}'
Push-Location clients/windows-setup
go build -ldflags "-s -w -H windowsgui -X main.platform=http://127.0.0.1:18099" -o ../../helper.exe .
Pop-Location
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
function Shot($name) {
  $b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
  $i = New-Object System.Drawing.Bitmap $b.Width, $b.Height
  [System.Drawing.Graphics]::FromImage($i).CopyFromScreen(0, 0, 0, 0, $i.Size)
  $i.Save("$shots/$name.png")
}
$p = Start-Process ./helper.exe -PassThru
foreach ($n in 1..6) { Start-Sleep 3; Shot "start-$n" }
Add-Type -Name K -Namespace W -MemberDefinition '[DllImport("user32.dll")] public static extern void keybd_event(byte k, byte s, uint f, System.IntPtr e);'
[W.K]::keybd_event(0x5B, 0, 0, 0); [W.K]::keybd_event(0x4E, 0, 0, 0); [W.K]::keybd_event(0x4E, 0, 2, 0); [W.K]::keybd_event(0x5B, 0, 2, 0)
Start-Sleep 3; Shot "notifications"
Start-Process ./helper.exe; Start-Sleep 3; Shot "second-start"
Get-Process | Where-Object MainWindowTitle | Select-Object ProcessName, MainWindowTitle | Format-Table | Out-String | Write-Host
Write-Host "exited: $($p.HasExited)"
Stop-Process $p, $fake
