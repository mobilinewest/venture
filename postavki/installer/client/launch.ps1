<#
  Запуск программы учёта на рабочем месте.
  Берёт адрес сервера из client.ini; если сервер не отвечает — ищет его в локальной сети (UDP 8091),
  запоминает новый адрес и открывает программу отдельным окном (Edge или Chrome в режиме приложения).
  Программа живёт в трее (значок у часов): окно открывается по щелчку, при долгом простое и при сворачивании
  прячется в трей, о новых сообщениях чата сообщает всплывающей подсказкой. Повторный запуск показывает уже открытое окно.
  Ключи: -Find — только найти сервер и вывести адрес (используется установщиком); -Change — задать адрес вручную;
         -Tray — метка автозапуска при входе в Windows; окно всё равно открывается обычным и не прячется.
  Журнал запуска: %LOCALAPPDATA%\MobilineUchet\launch.log
#>
param([switch]$Find, [switch]$Change, [switch]$Tray)
$here = Split-Path -Parent $PSCommandPath
$ini = Join-Path $here "client.ini"
Add-Type -AssemblyName Microsoft.VisualBasic, System.Windows.Forms
$ver = "2027.01.10"
$logFile = Join-Path $env:LOCALAPPDATA "MobilineUchet\launch.log"
function Log($m) {
    try {
        New-Item -ItemType Directory -Force -Path (Split-Path $logFile) | Out-Null
        if ((Test-Path $logFile) -and (Get-Item $logFile).Length -gt 200kb) { Get-Content $logFile -Tail 300 -Encoding UTF8 | Set-Content $logFile -Encoding UTF8 }
        Add-Content $logFile ("{0:yyyy-MM-dd HH:mm:ss} [{1}] {2}" -f (Get-Date), $PID, $m) -Encoding UTF8
    } catch {}
}

function Find-Server {
    $u = New-Object System.Net.Sockets.UdpClient
    try {
        $u.EnableBroadcast = $true
        $u.Client.ReceiveTimeout = 1500
        $msg = [Text.Encoding]::ASCII.GetBytes("MOBILINE_UCHET?")
        [void]$u.Send($msg, $msg.Length, (New-Object Net.IPEndPoint ([Net.IPAddress]::Broadcast), 8091))
        $ep = New-Object Net.IPEndPoint ([Net.IPAddress]::Any), 0
        $r = $u.Receive([ref]$ep)
        $j = [Text.Encoding]::UTF8.GetString($r) | ConvertFrom-Json
        if ($j.app -eq "mobiline-uchet") { return "http://$($ep.Address):$($j.port)/" }
    } catch {} finally { $u.Close() }
    return $null
}
function Test-Server($url) {
    if (-not $url) { return $false }
    try { return ((Invoke-WebRequest ($url.TrimEnd("/") + "/api/ping") -UseBasicParsing -TimeoutSec 3).StatusCode -eq 200) } catch { return $false }
}
function Normalize($s) { $s = "$s".Trim(); if (-not $s) { return "" }; if ($s -notmatch "^https?://") { $s = "http://$s" }; if ($s -notmatch ":\d+(/|$)") { $s = $s.TrimEnd("/") + ":8090" }; return $s.TrimEnd("/") + "/" }
$uIni = Join-Path $env:LOCALAPPDATA "MobilineUchet\client.ini"   # личные настройки (папка программы может быть только для чтения)
function Read-Ini($f, $k) { if (Test-Path $f) { $l = Get-Content $f -Encoding UTF8 | Where-Object { $_ -like "$k=*" } | Select-Object -First 1; if ($l) { return $l.Substring($k.Length + 1) } }; return $null }
function Get-Ini($k, $def) { foreach ($f in @($uIni, $ini)) { $v = Read-Ini $f $k; if ($v) { return $v } }; return $def }
function Get-Url { $v = Get-Ini "url" ""; if ($v) { return (Normalize $v) }; return "" }
function Set-Ini($k, $v) {
    New-Item -ItemType Directory -Force -Path (Split-Path $uIni) | Out-Null
    $lines = @(); if (Test-Path $uIni) { $lines = @(Get-Content $uIni -Encoding UTF8 | Where-Object { $_ -notlike "$k=*" }) }
    if (-not ($lines -contains "[server]")) { $lines = @("[server]") + $lines }
    ($lines + "$k=$v") | Set-Content $uIni -Encoding UTF8
}
function Set-Url($u) { Set-Ini "url" $u }

if ($Find) { $f = Find-Server; if ($f) { Write-Output $f }; exit 0 }
$elevated = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
Log "запуск $ver; autostart=$([bool]$Tray) change=$([bool]$Change) admin=$elevated"

# --- один экземпляр: повторный запуск просто показывает окно ---
$created = $false
$mutex = New-Object System.Threading.Mutex($true, "Local\MobilineUchetTray", [ref]$created)
$showEv = New-Object System.Threading.EventWaitHandle($false, [System.Threading.EventResetMode]::AutoReset, "Local\MobilineUchetShow")
if (-not $created -and -not $Change) { Log "уже запущена — показываю окно"; [void]$showEv.Set(); exit 0 }

$url = Get-Url
if ($Change -or -not (Test-Server $url)) {
    $found = if ($Change) { $null } else { Find-Server }
    # другой адрес — только с согласия: по сети может отозваться подставной сервер и собрать пароли
    if ($found -and $url -and $found -ne $url) {
        $ans = [System.Windows.Forms.MessageBox]::Show("Сервер учёта по прежнему адресу ($url) не отвечает.`n`nВ сети найден сервер по другому адресу: $found`n`nПодключаться к нему? Если вы не меняли компьютер-сервер и сеть — ответьте «Нет» и спросите администратора.", "Учёт Mobiline West", "YesNo", "Warning")
        if ($ans -ne "Yes") { $found = $null }
    }
    if ($found -and (Test-Server $found)) { $url = $found; Set-Url $url }
    else {
        $msg = if ($Change) { "Адрес сервера учёта:" } else { "Сервер учёта не отвечает ($url).`n`nПроверьте, что компьютер-сервер включён и подключён к той же сети, или введите его адрес (например 192.168.1.10):" }
        $in = [Microsoft.VisualBasic.Interaction]::InputBox($msg, "Учёт Mobiline West", ($url -replace "^http://|/$", ""))
        if (-not $in) { exit 0 }
        $url = Normalize $in
        if (-not (Test-Server $url)) {
            [System.Windows.Forms.MessageBox]::Show("По адресу $url сервер учёта не найден.", "Учёт Mobiline West", "OK", "Warning") | Out-Null
            exit 1
        }
        Set-Url $url
    }
}


# --- защищённый адрес (https://uchet.local:8443): нужен для входа по Windows Hello; сертификат сервера ставится один раз ---
function Try-Secure($base) {
    try {
        $j = Invoke-RestMethod ($base.TrimEnd("/") + "/api/secure") -TimeoutSec 3
        if (-not $j.https) { return $null }
        $s = "https://$($j.name):$($j.https)/"
        if (Test-Server $s) { return $s }
        $tmp = Join-Path $env:TEMP "uchet-mobiline-ca.crt"
        Invoke-WebRequest ($base.TrimEnd("/") + "/ca.crt") -OutFile $tmp -UseBasicParsing -TimeoutSec 5
        $thumb = (New-Object Security.Cryptography.X509Certificates.X509Certificate2 $tmp).Thumbprint
        $ans = [System.Windows.Forms.MessageBox]::Show("Для защищённого входа нужно один раз установить сертификат сервера учёта.`n`nОтпечаток: $thumb`n`nСверьте его с отпечатком в файле «Адрес программы учёта» на компьютере-сервере. Совпадает?", "Учёт Mobiline West", "YesNo", "Question")
        if ($ans -ne "Yes") { Set-Ini "secure" "0"; Remove-Item $tmp -ErrorAction SilentlyContinue; return $null }
        Import-Certificate -FilePath $tmp -CertStoreLocation Cert:\CurrentUser\Root | Out-Null   # Windows спросит подтверждение
        Remove-Item $tmp -ErrorAction SilentlyContinue
        if (Test-Server $s) { return $s }
    } catch { if ("$_" -match "cancel|отмен|denied") { Set-Ini "secure" "0" } }
    return $null
}
$open = $url
if ((Get-Ini "secure" "1") -ne "0" -and $url -like "http://*") { $sec = Try-Secure $url; if ($sec) { $open = $sec } }

if (-not $created) {   # программа уже открыта (меняли адрес сервера) — новый адрес подхватится при следующем запуске
    [System.Windows.Forms.MessageBox]::Show("Адрес сервера сохранён: $url`n`nЗакройте программу (значок в трее → «Выход») и откройте её снова.", "Учёт Mobiline West", "OK", "Information") | Out-Null
    exit 0
}

# --- окно программы: Edge или Chrome в режиме приложения, со своим профилем ---
$prof = Join-Path $env:LOCALAPPDATA "MobilineUchet\browser"
New-Item -ItemType Directory -Force -Path $prof | Out-Null
$browsers = @("${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe", "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe",
    "$env:ProgramFiles\Google\Chrome\Application\chrome.exe", "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
    "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe")
$b = $browsers | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $b) { Start-Process $url; exit 0 }
$exeName = [IO.Path]::GetFileName($b)
$bargs = @("--app=$open", "--user-data-dir=`"$prof`"", "--no-first-run", "--no-default-browser-check", "--disable-features=Translate", "--window-size=1400,900")

Add-Type -ReferencedAssemblies System.Windows.Forms, System.Drawing -TypeDefinition @"
using System; using System.Text; using System.Collections.Generic; using System.Runtime.InteropServices;
public static class UchetWin {
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
  [DllImport("user32.dll")] public static extern bool IsWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern IntPtr GetWindow(IntPtr h, uint cmd);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetClassName(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] public static extern IntPtr PostMessage(IntPtr h, uint m, IntPtr w, IntPtr l);
  delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc f, IntPtr l);
  [StructLayout(LayoutKind.Sequential)] struct LII { public uint cb; public uint t; }
  [DllImport("user32.dll")] static extern bool GetLastInputInfo(ref LII i);
  public static uint IdleMs() { LII i = new LII(); i.cb = (uint)Marshal.SizeOf(i); GetLastInputInfo(ref i); uint d = unchecked((uint)Environment.TickCount - i.t); return d > 0x7FFFFFFF ? 0u : d; }
  public static string Title(IntPtr h) { StringBuilder t = new StringBuilder(256); GetWindowText(h, t, 256); return t.ToString(); }
  public static IntPtr Find(int[] pids) {
    IntPtr found = IntPtr.Zero, any = IntPtr.Zero; HashSet<int> set = new HashSet<int>(pids);
    EnumWindows(delegate(IntPtr h, IntPtr l) {
      uint pid; GetWindowThreadProcessId(h, out pid);
      if (!set.Contains((int)pid) || !IsWindowVisible(h) || GetWindow(h, 4) != IntPtr.Zero) return true;
      StringBuilder c = new StringBuilder(64); GetClassName(h, c, 64);
      if (c.ToString() != "Chrome_WidgetWin_1" || Title(h).Length == 0) return true;
      if (Title(h).Contains("\u0423\u0447\u0451\u0442")) { found = h; return false; }   // окно самой программы («Учёт…»), а не окно биржевой площадки
      if (any == IntPtr.Zero) any = h; return true;
    }, IntPtr.Zero);
    return found != IntPtr.Zero ? found : any;
  }
}
"@

$state = @{ hwnd = [IntPtr]::Zero; pids = @(); lastPids = [DateTime]::MinValue; started = Get-Date; hidden = $false; unread = 0; tipShown = $false; closedTip = $false; lastErr = ""; lastStart = [DateTime]::MinValue; lastTick = [DateTime]::MinValue }
function Get-Pids {
    $flt = "Name='$exeName'"
    @(Get-CimInstance Win32_Process -Filter $flt -ErrorAction Stop | Where-Object { $_.CommandLine -and $_.CommandLine.Contains($prof) } | ForEach-Object { [int]$_.ProcessId })
}
function Show-App {
    if (-not [UchetWin]::IsWindow($state.hwnd)) {
        if (((Get-Date) - $state.lastStart).TotalSeconds -lt 10) { return }   # окно уже открывается
        $state.lastStart = Get-Date; Log "открываю окно заново"
        Start-Process $b -ArgumentList $bargs; return
    }
    [void][UchetWin]::ShowWindow($state.hwnd, 9); [void][UchetWin]::ShowWindow($state.hwnd, 5); [void][UchetWin]::SetForegroundWindow($state.hwnd)
    $state.hidden = $false
    Log "окно показано"
}
function Hide-App($why) {
    if (-not [UchetWin]::IsWindow($state.hwnd)) { return }
    [void][UchetWin]::ShowWindow($state.hwnd, 0); $state.hidden = $true; Log "окно спрятано в значок: $why"
    if (-not $state.tipShown) { $notify.ShowBalloonTip(4000, "Учёт Mobiline West", "$why Программа работает в трее — щёлкните значок, чтобы открыть.", "Info"); $state.tipShown = $true }
}

$idleMin = [int](Get-Ini "idle2" "0")
$notify = New-Object System.Windows.Forms.NotifyIcon
$icoPath = Join-Path $here "uchet.ico"
# у сервера запуск лежит в tools\, а значок — на уровень выше
if (-not (Test-Path $icoPath)) { $icoPath = Join-Path (Split-Path $here -Parent) "uchet.ico" }
$notify.Icon = if (Test-Path $icoPath) { New-Object System.Drawing.Icon $icoPath } else { [System.Drawing.SystemIcons]::Application }
$notify.Text = "Учёт Mobiline West"
$notify.Visible = $true
$menu = New-Object System.Windows.Forms.ContextMenuStrip
[void]$menu.Items.Add("Открыть программу", $null, { Show-App })
[void]$menu.Items.Add("Свернуть в трей", $null, { Hide-App "" })
$idleItem = New-Object System.Windows.Forms.ToolStripMenuItem "Сворачивать при простое"
foreach ($m in 5, 15, 30, 60, 0) {
    $it = New-Object System.Windows.Forms.ToolStripMenuItem ($(if ($m) { "через $m мин" } else { "никогда" }))
    $it.Tag = $m; $it.Checked = ($m -eq $idleMin)
    $it.add_Click({ param($s) $script:idleMin = [int]$s.Tag; Set-Ini "idle2" $s.Tag; foreach ($x in $idleItem.DropDownItems) { $x.Checked = ($x.Tag -eq $s.Tag) } })
    [void]$idleItem.DropDownItems.Add($it)
}
[void]$menu.Items.Add($idleItem)
[void]$menu.Items.Add("Сменить адрес сервера…", $null, { Start-Process "wscript.exe" -ArgumentList "`"$(Join-Path $here 'launch.vbs')`" /change" })
[void]$menu.Items.Add("Открыть журнал запуска (версия $ver)", $null, { Start-Process "notepad.exe" -ArgumentList "`"$logFile`"" })
[void]$menu.Items.Add("-")
[void]$menu.Items.Add("Выход", $null, { Log "выход через меню"; if ([UchetWin]::IsWindow($state.hwnd)) { [void][UchetWin]::PostMessage($state.hwnd, 0x10, [IntPtr]::Zero, [IntPtr]::Zero) }; $notify.Visible = $false; [System.Windows.Forms.Application]::Exit() })
$notify.ContextMenuStrip = $menu
$notify.add_MouseClick({ param($s, $e) if ($e.Button -eq [System.Windows.Forms.MouseButtons]::Left) { if ($state.hidden -or -not [UchetWin]::IsWindowVisible($state.hwnd)) { Show-App } else { Hide-App "" } } })
$notify.add_BalloonTipClicked({ Show-App })

Log "браузер: $b"
$state.lastStart = Get-Date
Start-Process $b -ArgumentList $bargs

$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 1000
$timer.add_Tick({
    try {
        $now = Get-Date
        if ($state.lastTick -ne [DateTime]::MinValue -and ($now - $state.lastTick).TotalSeconds -gt 60) { Log "перерыв в работе $([int]($now - $state.lastTick).TotalSeconds) с (вероятно, компьютер спал)" }
        $state.lastTick = $now
        if ($showEv.WaitOne(0)) { Show-App }
        # Сам запуск никогда не завершается: полный выход — только «Выход» в меню значка.
        if (-not [UchetWin]::IsWindow($state.hwnd)) {
            if ($state.hwnd -ne [IntPtr]::Zero) {       # окно пропало: закрыли крестиком или закрылся браузер
                $wasHidden = $state.hidden
                $state.hwnd = [IntPtr]::Zero; $state.hidden = $false
                $notify.Text = "Учёт Mobiline West — щёлкните, чтобы открыть"
                $left = try { @(Get-Pids).Count } catch { "ошибка WMI: $_" }
                Log "окно пропало (было спрятано=$wasHidden, процессов браузера: $left)"
                if (-not $state.closedTip) { $notify.ShowBalloonTip(4000, "Учёт Mobiline West", "Окно закрыто. Щёлкните значок, чтобы открыть. Выйти совсем: правая кнопка → «Выход».", "Info"); $state.closedTip = $true }
            }
            if (($now - $state.lastPids).TotalSeconds -lt 4) { return }
            $state.lastPids = $now
            $state.pids = @(Get-Pids)
            if ($state.pids.Count) {
                $h = [UchetWin]::Find([int[]]$state.pids)
                if ($h -ne [IntPtr]::Zero) {
                    $state.hwnd = $h; $state.hidden = $false; Log "окно найдено"
                    if ([UchetWin]::IsIconic($h)) { [void][UchetWin]::ShowWindow($h, 9); Log "окно открылось свёрнутым — разворачиваю" }
                }
            }
            return
        }
        $title = [UchetWin]::Title($state.hwnd)
        $notify.Text = $(if ($title.Length -gt 60) { $title.Substring(0, 60) } else { $title })
        $n = 0; if ($title -match "^\((\d+)\+?\)") { $n = [int]$Matches[1] }
        if ($n -gt $state.unread -and ($state.hidden -or [UchetWin]::IsIconic($state.hwnd))) { $notify.ShowBalloonTip(5000, "Учёт Mobiline West", "Новые сообщения в чате: $n", "Info") }
        $state.unread = $n
        $vis = [UchetWin]::IsWindowVisible($state.hwnd)
        if ($vis -and [UchetWin]::IsIconic($state.hwnd)) { Hide-App "Окно свёрнуто." }
        elseif ($vis -and $idleMin -gt 0 -and [UchetWin]::IdleMs() -gt $idleMin * 60000) { Hide-App "Долгий простой — окно спрятано." }
    } catch { if ("$_" -ne $state.lastErr) { $state.lastErr = "$_"; Log "ошибка: $_" } }
})
$timer.Start()
[System.Windows.Forms.Application]::Run()
$notify.Dispose(); $mutex.ReleaseMutex()
