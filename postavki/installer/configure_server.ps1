<#
  Настройка сервера учёта. Запускается установщиком MobilineUchet-Server-Setup.exe (с правами администратора).
  1) находит Python 3 или устанавливает официальный Python 3.12 (winget, иначе загрузка с python.org);
  2) ставит библиотеки из папки wheels (без интернета), при неудаче — из интернета;
  3) открывает порты: TCP 8090 (программа) и UDP 8091 (автопоиск сервера рабочими местами);
  4) регистрирует задачу «MobilineUchet»: сервер стартует при включении компьютера, без окна, и перезапускается при сбое;
  5) проверяет, что сервер отвечает, и пишет на общий рабочий стол файл с адресом для сотрудников.
  Код выхода 0 — успех.
#>
param([Parameter(Mandatory = $true)][string]$Dir, [int]$Port = 8090, [switch]$Remove)
$ErrorActionPreference = "Stop"
$Dir = (Resolve-Path -LiteralPath $Dir).Path.TrimEnd("\")   # «C:\папка\.» из .bat -> «C:\папка»
Get-ChildItem -LiteralPath $Dir -Recurse -File -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue   # снять отметку «скачано из интернета»
$Task = "MobilineUchet"
function Say($t) { Write-Output $t }
$LinkName = "Учёт Mobiline West"
function Get-LinkPaths {
    $sm = Join-Path ([Environment]::GetFolderPath("CommonPrograms")) $LinkName
    @{ Desk = Join-Path ([Environment]::GetFolderPath("CommonDesktopDirectory")) "$LinkName.lnk"; Menu = $sm
       Start = Join-Path ([Environment]::GetFolderPath("CommonStartup")) "$LinkName.lnk" }
}
function Remove-Shortcuts {
    $p = Get-LinkPaths
    Remove-Item -LiteralPath $p.Desk, $p.Start, (Join-Path ([Environment]::GetFolderPath("CommonDesktopDirectory")) "$LinkName.url") -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath (Join-Path $p.Menu "$LinkName.lnk"), (Join-Path $p.Menu "$LinkName.url") -Force -ErrorAction SilentlyContinue
}
# Ярлыки «Учёт Mobiline West»: программа открывается отдельным окном (не вкладкой браузера) и сворачивается в трей
function New-AppShortcuts {
    $vbs = Join-Path $PSScriptRoot "launch.vbs"
    if (-not (Test-Path (Join-Path $PSScriptRoot "launch.ps1")) -or -not (Test-Path $vbs)) { Say "ВНИМАНИЕ: нет файлов tools\launch.ps1 / launch.vbs — ярлык окна-приложения не создан."; return }
    @("[server]", "url=http://127.0.0.1:$Port/") | Set-Content -Encoding UTF8 (Join-Path $PSScriptRoot "client.ini")
    Remove-Shortcuts
    $p = Get-LinkPaths
    New-Item -ItemType Directory -Force -Path $p.Menu | Out-Null
    $sh = New-Object -ComObject WScript.Shell
    $ico = Join-Path $Dir "uchet.ico"
    foreach ($x in @(@($p.Desk, ""), @((Join-Path $p.Menu "$LinkName.lnk"), ""), @($p.Start, " /tray"))) {
        $l = $sh.CreateShortcut($x[0])
        $l.TargetPath = Join-Path $env:WINDIR "System32\wscript.exe"
        $l.Arguments = "`"$vbs`"" + $x[1]
        $l.WorkingDirectory = $PSScriptRoot
        if (Test-Path $ico) { $l.IconLocation = "$ico,0" }
        $l.Description = "Программа учёта Mobiline West"
        $l.Save()
    }
    Say "Ярлык «$LinkName» на рабочем столе: программа открывается отдельным окном, при простое уходит в трей (значок у часов)."
}

if ($Remove) {
    Stop-ScheduledTask -TaskName $Task -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $Task -Confirm:$false -ErrorAction SilentlyContinue
    Get-NetFirewallRule -DisplayName "Mobiline Uchet*" -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    Get-Process pythonw, python -ErrorAction SilentlyContinue | Where-Object { $_.Path -and (Get-CimInstance Win32_Process -Filter "ProcessId=$($_.Id)").CommandLine -like "*$Dir*server.py*" } | Stop-Process -Force -ErrorAction SilentlyContinue
    Remove-Shortcuts
    Say "Автозапуск, ярлыки и правила брандмауэра удалены."
    exit 0
}

function Find-Python {
    $old = $ErrorActionPreference; $ErrorActionPreference = "SilentlyContinue"
    try {
        foreach ($c in @(@("py", "-3"), @("python"))) {
            if (-not (Get-Command $c[0] -ErrorAction SilentlyContinue)) { continue }
            $extra = @($c | Select-Object -Skip 1)
            $p = & $c[0] @extra -c "import sys;print(sys.executable) if sys.version_info>=(3,10) else None" 2>$null
            if ($p) { $p = "$p".Trim() }
            if ($p -and (Test-Path $p) -and ($p -notmatch "WindowsApps") -and ($p -notlike "$env:SystemDrive\Users\*")) { return $p }
        }
        $cand = Get-ChildItem "C:\Program Files\Python3*\python.exe", "C:\Python3*\python.exe" -ErrorAction SilentlyContinue |
            Where-Object { $_.FullName -match "Python3(1[0-9])" } | Sort-Object FullName -Descending | Select-Object -First 1
        if ($cand) { return $cand.FullName }
        return $null
    } finally { $ErrorActionPreference = $old }
}

# Папка сервера: базу, ключи и программу могут менять только SYSTEM и администраторы.
# Только для установки установщиком (не для запуска .bat из произвольной папки) и не для корня диска.
function Protect-ServerFolder {
    $reg = (Get-ItemProperty "HKLM:\Software\MobilineUchet\Server" -ErrorAction SilentlyContinue).Dir
    if (-not $reg -or $reg.TrimEnd("\") -ne $Dir -or $Dir.Length -le 3) {
        Say "ВНИМАНИЕ: сервер запущен не из установленной папки — права доступа к ней не менялись. Для защиты базы установите сервер установщиком."; return
    }
    New-Item -ItemType Directory -Force -Path (Join-Path $Dir "Прайсы"), (Join-Path $Dir "Копии") | Out-Null
    $ok = $true
    function Acl($path, $rules) { & icacls.exe $path @rules | Out-Null; if ($LASTEXITCODE -ne 0) { Set-Variable ok $false -Scope 1 } }
    Acl $Dir @("/inheritance:r", "/grant:r", "*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F")
    # рабочему столу на самом сервере нужны запуск программы и значок; прайсы кладут обычные пользователи
    Acl (Join-Path $Dir "tools") @("/grant:r", "*S-1-5-32-545:(OI)(CI)RX")
    Acl (Join-Path $Dir "uchet.ico") @("/grant:r", "*S-1-5-32-545:RX")
    Acl (Join-Path $Dir "Прайсы") @("/grant:r", "*S-1-5-32-545:(OI)(CI)M")
    if ($ok) { Say "Доступ к базе и файлам сервера оставлен только администраторам." }
    else { Say "ВНИМАНИЕ: права на папку $Dir настроены не полностью — проверьте, что обычные пользователи не могут её менять." }
}

try {
    # --- 1. Python ---
    Say "== Python"
    $py = Find-Python
    if (-not $py) {
        $ErrorActionPreference = "Continue"
        if (Get-Command winget -ErrorAction SilentlyContinue) {
            Say "Python не найден — устанавливаю Python 3.12 через winget..."
            winget install -e --id Python.Python.3.12 --scope machine --silent --accept-package-agreements --accept-source-agreements 2>&1 | Out-String | Write-Output
            $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
            $py = Find-Python
        }
        if (-not $py) {
            Say "Загружаю установщик Python 3.12 с python.org..."
            [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
            $exe = Join-Path $env:TEMP "python-3.12.8-amd64.exe"
            Invoke-WebRequest "https://www.python.org/ftp/python/3.12.8/python-3.12.8-amd64.exe" -OutFile $exe -UseBasicParsing
            $sig = Get-AuthenticodeSignature $exe
            if ($sig.Status -ne "Valid" -or $sig.SignerCertificate.Subject -notmatch "Python Software Foundation") { throw "Подпись загруженного установщика Python не прошла проверку." }
            Start-Process $exe -ArgumentList "/quiet InstallAllUsers=1 PrependPath=1 Include_test=0 Include_launcher=1" -Wait
            Remove-Item $exe -ErrorAction SilentlyContinue
            $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
            $py = Find-Python
        }
        $ErrorActionPreference = "Stop"
        if (-not $py) { throw "Не удалось установить Python. Установите Python 3.12 с python.org (галочка «Add python.exe to PATH») и запустите установку сервера ещё раз." }
    }
    Say "Python: $py"
    $pyw = Join-Path (Split-Path $py) "pythonw.exe"
    if (-not (Test-Path $pyw)) { $pyw = $py }

    # --- 2. Библиотеки ---
    Say "== Библиотеки (помощник Claude, сборка каталога из прайсов)"
    $ErrorActionPreference = "Continue"
    $wh = Join-Path $Dir "wheels"
    # вывод pip — обычным текстом (иначе PowerShell показывает его предупреждения красным как «NativeCommandError»)
    & $py -m pip install --disable-pip-version-check --no-warn-script-location --no-index --find-links "$wh" anthropic openpyxl pillow cryptography pypdf pypdfium2 xlrd 2>&1 | ForEach-Object { "$_" } | Out-String | Write-Output
    if ($LASTEXITCODE -ne 0) {
        Say "Из комплекта не подошло (другая версия Python) — загружаю из интернета, это нормально..."
        & $py -m pip install --disable-pip-version-check --no-warn-script-location anthropic openpyxl pillow cryptography pypdf pypdfium2 xlrd 2>&1 | ForEach-Object { "$_" } | Out-String | Write-Output
        if ($LASTEXITCODE -ne 0) { Say "ВНИМАНИЕ: библиотеки не установлены. Сервер будет работать, но без помощника и автосборки каталога." }
    }
    $ErrorActionPreference = "Stop"

    Say "== Защита папки сервера"
    try { Protect-ServerFolder } catch { Say "ВНИМАНИЕ: права на папку не изменены: $($_.Exception.Message)" }

    # --- 3. Брандмауэр ---
    Say "== Брандмауэр: порт $Port (программа) и 8091 (автопоиск)"
    Get-NetFirewallRule -DisplayName "Mobiline Uchet*" -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    New-NetFirewallRule -DisplayName "Mobiline Uchet $Port" -Direction Inbound -Protocol TCP -LocalPort $Port -Action Allow -Profile Private, Domain | Out-Null
    New-NetFirewallRule -DisplayName "Mobiline Uchet discovery" -Direction Inbound -Protocol UDP -LocalPort 8091 -Action Allow -Profile Private, Domain | Out-Null
    New-NetFirewallRule -DisplayName "Mobiline Uchet HTTPS 8443" -Direction Inbound -Protocol TCP -LocalPort 8443 -Action Allow -Profile Private, Domain | Out-Null
    New-NetFirewallRule -DisplayName "Mobiline Uchet name uchet.local" -Direction Inbound -Protocol UDP -LocalPort 5353 -Action Allow -Profile Private, Domain | Out-Null
    $pub = Get-NetConnectionProfile -ErrorAction SilentlyContinue | Where-Object { $_.NetworkCategory -eq "Public" }
    if ($pub) { Say "ВНИМАНИЕ: сеть «$($pub[0].Name)» отмечена как общественная — рабочие места могут не подключиться. В параметрах Windows сделайте её «Частной»." }

    # --- 4. Автозапуск ---
    Say "== Автозапуск сервера"
    if (Get-ScheduledTask -TaskName $Task -ErrorAction SilentlyContinue) { Stop-ScheduledTask -TaskName $Task -ErrorAction SilentlyContinue; Start-Sleep 2 }
    $db = Join-Path $Dir "baza.sqlite"
    $taskArgs = "`"$Dir\server.py`" --port $Port --db `"$db`" --log `"$Dir\server.log`""
    $action = New-ScheduledTaskAction -Execute $pyw -Argument $taskArgs -WorkingDirectory $Dir
    $trigger = New-ScheduledTaskTrigger -AtStartup
    $principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
    Register-ScheduledTask -TaskName $Task -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Description "Сервер учёта Mobiline West (порт $Port)" -Force | Out-Null
    Start-ScheduledTask -TaskName $Task

    Say "== Проверка"
    $ok = $false
    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep 1
        try { if ((Invoke-WebRequest "http://127.0.0.1:$Port/api/ping" -UseBasicParsing -TimeoutSec 3).StatusCode -eq 200) { $ok = $true; break } } catch {}
    }
    if (-not $ok) { throw "Сервер не ответил. Журнал: $Dir\server.log (порт $Port может быть занят другой программой)." }

    # --- 5. Ярлык окна-приложения ---
    Say "== Ярлык программы"
    try { New-AppShortcuts } catch { Say "ВНИМАНИЕ: ярлык не создан: $($_.Exception.Message)" }

    # --- 6. Адрес для сотрудников ---
    $ips = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" -and $_.PrefixOrigin -ne "WellKnown" } | Select-Object -ExpandProperty IPAddress
    $lines = @("Программа учёта Mobiline West — сервер на компьютере $env:COMPUTERNAME", "",
        "Рабочие места: запустите MobilineUchet-Client-Setup.exe — он найдёт сервер сам.",
        "Или откройте в браузере:")
    foreach ($ip in $ips) { $lines += "   http://${ip}:$Port" }
    $lines += ""
    $lines += "Телефоны (iPhone) и вход по Face ID / Windows Hello — защищённый адрес:"
    $lines += "   https://uchet.local:8443"
    $lines += "   (один раз установите сертификат: http://<адрес сервера>:$Port/ca.crt — подробно в программе: Настройки → Сеть → «Телефон и Face ID»)"
    $caFile = Join-Path $Dir "certs\ca.crt"
    if (Test-Path $caFile) {
        try { $lines += "   Отпечаток сертификата (сверьте, когда Windows спросит о доверии): $((New-Object Security.Cryptography.X509Certificates.X509Certificate2 $caFile).Thumbprint)" } catch {}
    }
    $lines += "   http://$($env:COMPUTERNAME.ToLower()):$Port"
    $lines += ""
    $lines += "Чтобы адрес не менялся, закрепите IP этого компьютера в роутере (DHCP reservation)."
    $lines += "База: $db    Журнал: $Dir\server.log"
    $desk = [Environment]::GetFolderPath("CommonDesktopDirectory")
    $lines | Set-Content -Encoding UTF8 (Join-Path $desk "Адрес программы учёта.txt")
    $lines | Set-Content -Encoding UTF8 (Join-Path $Dir "Адрес для сотрудников.txt")
    & icacls.exe (Join-Path $Dir "Адрес для сотрудников.txt") /grant "*S-1-5-32-545:R" | Out-Null
    $lines | ForEach-Object { Say $_ }
    exit 0
} catch {
    Say ""
    Say "ОШИБКА: $($_.Exception.Message)"
    exit 1
}
