<#
  Запуск программы учёта на рабочем месте.
  Берёт адрес сервера из client.ini; если сервер не отвечает — ищет его в локальной сети (UDP 8091),
  запоминает новый адрес и открывает программу отдельным окном (Edge или Chrome в режиме приложения).
  Ключи: -Find — только найти сервер и вывести адрес (используется установщиком); -Change — задать адрес вручную.
#>
param([switch]$Find, [switch]$Change)
$here = Split-Path -Parent $PSCommandPath
$ini = Join-Path $here "client.ini"
Add-Type -AssemblyName Microsoft.VisualBasic, System.Windows.Forms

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
function Get-Url { if (Test-Path $ini) { $l = Get-Content $ini -Encoding UTF8 | Where-Object { $_ -like "url=*" } | Select-Object -First 1; if ($l) { return (Normalize $l.Substring(4)) } }; return "" }
function Set-Url($u) { "[server]`r`nurl=$u`r`n" | Set-Content $ini -Encoding UTF8 }

if ($Find) { $f = Find-Server; if ($f) { Write-Output $f }; exit 0 }

$url = Get-Url
if ($Change -or -not (Test-Server $url)) {
    $found = if ($Change) { $null } else { Find-Server }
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

$browsers = @("${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe", "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe",
    "$env:ProgramFiles\Google\Chrome\Application\chrome.exe", "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
    "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe")
$b = $browsers | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if ($b) { Start-Process $b -ArgumentList "--app=$url" } else { Start-Process $url }
