<#
  Проверка установщиков на настоящей Windows (запускается в GitHub Actions, windows-latest; на рабочем компьютере не запускать:
  ставит и удаляет сервер учёта). Шаги: прежняя версия → обновление поверх с сохранением базы → чтение PDF →
  перезапуск → рабочее место и значок у часов → удаление (база остаётся).
#>
param([Parameter(Mandatory = $true)][string]$New, [string]$Old = "", [Parameter(Mandatory = $true)][string]$Pdf, [Parameter(Mandatory = $true)][string]$Version)
$ErrorActionPreference = "Stop"
$base = "http://127.0.0.1:8090"
$dir = "C:\MobilineUchet"
function Step($t) { Write-Output "`n=== $t" }
function Check($ok, $what) { if (-not $ok) { if (Test-Path "$dir\server.log") { Get-Content "$dir\server.log" -Tail 40 -Encoding UTF8 }; throw "НЕ ПРОШЛО: $what" }; Write-Output "  ок: $what" }
function Install($exe) { $p = Start-Process $exe -ArgumentList "/S" -Wait -PassThru; return $p.ExitCode }
function Wait-Ping($up = $true) {
    for ($i = 0; $i -lt 60; $i++) {
        try { $r = Invoke-WebRequest "$base/api/ping" -UseBasicParsing -TimeoutSec 3; if ($up -and $r.StatusCode -eq 200) { return $true } } catch { if (-not $up) { return $true } }
        Start-Sleep 1
    }
    return $false
}
function Post($path, $body) { Invoke-RestMethod "$base/$path" -Method Post -ContentType "application/json" -Body ($body | ConvertTo-Json -Compress) -WebSession $script:web -TimeoutSec 120 }
$login = @{ login = "admin"; password = "secret-password-1" }
$web = New-Object Microsoft.PowerShell.Commands.WebRequestSession

if ($Old) {
    Step "Установка прежней версии"
    Check ((Install $Old) -eq 0) "прежний установщик завершился без ошибок"
    Check (Wait-Ping) "прежний сервер отвечает"
    [void](Post "api/setup" (@{ name = "Проверка" } + $login))
}

Step "Установка новой версии"
Check ((Install $New) -eq 0) "установщик завершился без ошибок"
Check (Wait-Ping) "сервер отвечает"
if ($Old) { [void](Post "api/login" $login); Check $true "после обновления вход со старым паролем — база сохранена" }
else { [void](Post "api/setup" (@{ name = "Проверка" } + $login)) }
foreach ($f in "server.py", "pdf_exact.py", "netsec.py", "tg_prices.py", "oldoffice.py", "kss_prices.py", "Vzaimoraschety.html", "baza.sqlite") { Check (Test-Path "$dir\$f") "есть $f" }
$html = (Invoke-WebRequest "$base/" -UseBasicParsing -WebSession $web).Content
Check ($html -match ('APP_VER=.' + [regex]::Escape($Version) + '.')) "программа отдаётся новой версии $Version"
$task = Get-ScheduledTask -TaskName MobilineUchet
Check ($task.State -eq "Running" -and $task.Principal.UserId -eq "SYSTEM") "задача автозапуска работает от SYSTEM"
Check (@(Get-NetFirewallRule -DisplayName "Mobiline Uchet*").Count -ge 4) "правила брандмауэра созданы"

Step "Чтение PDF на Windows (pypdfium2)"
$data = [Convert]::ToBase64String([IO.File]::ReadAllBytes((Resolve-Path $Pdf)))
$r = Post "api/pdfexact" @{ data = $data }
Check (@($r.pages[0].rows).Count -eq 4) "таблица спецификации прочитана"
Check (@($r.pages[1].labels).Count -eq 9) "подписи на плане прочитаны"
Check (@($r.pages[2].diagram).Count -eq 4) "структурная схема прочитана"
$p = Post "api/pdfpages" @{ data = $data; pages = @(2) }
Check ($p.pages[0].src.StartsWith("data:image/jpeg")) "лист плана превращается в картинку"

$t = Post "api/pdftext" @{ data = $data }
Check (@($t.pages).Count -eq 3) "текст PDF читается (pypdf)"
$py = (Get-ScheduledTask -TaskName MobilineUchet).Actions[0].Execute.Trim('"')
$py = Join-Path (Split-Path $py) "python.exe"
if (-not (Test-Path $py)) { $py = (Get-ChildItem $dir -Recurse -Filter python.exe | Select-Object -First 1).FullName }
$probe = Join-Path $env:TEMP "mem_probe.py"
Set-Content $probe -Encoding ASCII -Value @('import sys', 'sys.path.insert(0, sys.argv[1])', 'import server', 'assert server.limit_memory(600000000)',
    'try:', '    bytearray(900000000); print("allocated")', 'except MemoryError:', '    print("stopped")')
$out = & $py $probe $dir
Check ("$out".Trim().EndsWith("stopped")) "разбор PDF ограничен по памяти ($out)"

Step "Кнопка «Проверить этот компьютер»"
$sc = Post "api/selfcheck" @{}
$sc.checks | ForEach-Object { Write-Output ("    {0} {1} — {2}" -f $(if ($_.ok) { "+" } else { "-" }), $_.name, $_.detail) }
Check (@($sc.checks | Where-Object { -not $_.ok }).Count -eq 0) "самопроверка без замечаний"

Step "Вредные и очень большие PDF на этой Windows"
$env:UCHET_URL = $base; $env:UCHET_PASSWORD = $login.password      # атакуется установленный сервер
& $py (Join-Path $PSScriptRoot "..\tests\test_pdf_hostile.py")
Check ($LASTEXITCODE -eq 0) "на каждый вредный файл есть ответ, большой читается по частям"
[void](Invoke-WebRequest "$base/api/ping" -UseBasicParsing); Check $true "сервер после этого отвечает"

Step "Перезапуск"
Stop-ScheduledTask -TaskName MobilineUchet
Check (Wait-Ping $false) "сервер остановился"
Start-ScheduledTask -TaskName MobilineUchet
Check (Wait-Ping) "сервер снова отвечает"
[void](Post "api/login" $login); Check $true "вход после перезапуска"

Step "Рабочее место"
$client = Join-Path (Split-Path $New) "MobilineUchet-Client-Setup.exe"
Check ((Install $client) -eq 0) "установщик рабочего места завершился без ошибок"
$app = "$env:LOCALAPPDATA\MobilineUchet"
Check (Test-Path "$app\launch.ps1") "файлы рабочего места на месте"
"[server]`r`nurl=$base/`r`nsecure=0" | Set-Content -Encoding UTF8 "$app\client.ini"     # без окна про сертификат: на сборочной машине нажать «Да» некому
$tray = Start-Process powershell.exe -ArgumentList "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$app\launch.ps1`" -Tray" -PassThru
Start-Sleep 90
$log = if (Test-Path "$app\launch.log") { Get-Content "$app\launch.log" -Encoding UTF8 } else { @() }
$log | Write-Output
Check (-not $tray.HasExited) "значок у часов живёт 90 секунд, программа не закрылась сама"
Stop-Process -Id $tray.Id -Force

Step "Удаление"
$p = Start-Process "$app\uninstall.exe" -ArgumentList "/S" -Wait -PassThru
$p = Start-Process "$dir\uninstall.exe" -ArgumentList "/S" -PassThru
for ($i = 0; $i -lt 90 -and (Test-Path "$dir\server.py"); $i++) { Start-Sleep 1 }     # удаление идёт из временной копии
Start-Sleep 5
Check (-not (Test-Path "$dir\server.py")) "файлы программы удалены"
Check (-not (Get-ScheduledTask -TaskName MobilineUchet -ErrorAction SilentlyContinue)) "задача автозапуска удалена"
Check (Wait-Ping $false) "сервер не работает"
Check (Test-Path "$dir\baza.sqlite") "база данных сохранена"
Write-Output "`nВСЁ ПРОШЛО"
