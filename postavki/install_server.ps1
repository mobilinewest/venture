<#
  Установка сервера учёта на этот компьютер (Windows 10/11).
  Что делает:
    1) ставит Python 3 (через winget), если его нет, и библиотеки anthropic, openpyxl, pillow;
    2) копирует программу в папку C:\MobilineUchet (база baza.sqlite, если уже есть, не трогается);
    3) открывает порт 8090 в брандмауэре для локальной сети;
    4) регистрирует задачу «MobilineUchet», которая запускает сервер при включении компьютера
       (без окна, даже если никто не вошёл в Windows) и перезапускает его при сбое;
    5) создаёт на рабочем столе ярлык программы и файл с адресом для сотрудников.
  Запуск: двойной щелчок по «УСТАНОВИТЬ_СЕРВЕР.bat» (попросит права администратора).
#>
param([string]$Target = "C:\MobilineUchet", [int]$Port = 8090)
$ErrorActionPreference = "Stop"

# --- права администратора ---
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
    Start-Process powershell.exe -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Target `"$Target`" -Port $Port"
    exit
}
$Src = Split-Path -Parent $PSCommandPath
function Step($t) { Write-Host ""; Write-Host "== $t" -ForegroundColor Cyan }
function Fail($t) { Write-Host ""; Write-Host "ОШИБКА: $t" -ForegroundColor Red; Read-Host "Нажмите Enter, чтобы закрыть"; exit 1 }

try {
    # --- 1. Python ---
    Step "Проверяю Python"
    function Find-Python {
        $old = $ErrorActionPreference; $ErrorActionPreference = "SilentlyContinue"
        foreach ($c in @(@("py", "-3"), @("python"))) {
            if (-not (Get-Command $c[0] -ErrorAction SilentlyContinue)) { continue }
            $p = & $c[0] @($c[1..9] | Where-Object { $_ }) -c "import sys;print(sys.executable)" 2>$null
            if ($p) { $p = "$p".Trim() }
            if ($p -and (Test-Path $p) -and ($p -notmatch "WindowsApps")) { $ErrorActionPreference = $old; return $p }
        }
        $ErrorActionPreference = $old
        $cand = Get-ChildItem "C:\Program Files\Python3*\python.exe", "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe" -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -First 1
        if ($cand) { return $cand.FullName }
        return $null
    }
    $py = Find-Python
    if (-not $py) {
        if (Get-Command winget -ErrorAction SilentlyContinue) {
            Write-Host "Python не найден — устанавливаю (несколько минут)..."
            $ErrorActionPreference = "Continue"
            winget install -e --id Python.Python.3.12 --scope machine --silent --accept-package-agreements --accept-source-agreements 2>&1 | Out-Host
            $ErrorActionPreference = "Stop"
            $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
            $py = Find-Python
        }
        if (-not $py) {
            Start-Process "https://www.python.org/downloads/windows/"
            Fail "Python не установлен. Скачайте его с открывшейся страницы (при установке отметьте «Add python.exe to PATH») и запустите установку сервера ещё раз."
        }
    }
    Write-Host "Python: $py"
    $pyw = Join-Path (Split-Path $py) "pythonw.exe"
    if (-not (Test-Path $pyw)) { $pyw = $py }

    Step "Устанавливаю библиотеки (помощник Claude, сборка каталога)"
    $ErrorActionPreference = "Continue"            # pip пишет предупреждения в поток ошибок — это не сбой
    & $py -m pip install --upgrade --quiet pip 2>&1 | Out-Host
    & $py -m pip install --upgrade --quiet anthropic openpyxl pillow 2>&1 | Out-Host
    $pipOk = ($LASTEXITCODE -eq 0)
    $ErrorActionPreference = "Stop"
    if (-not $pipOk) { Write-Host "Библиотеки не установились (нет интернета?). Сервер будет работать, но без помощника и автосборки каталога." -ForegroundColor Yellow }

    # --- 2. Файлы программы ---
    Step "Копирую программу в $Target"
    $task = "MobilineUchet"
    if (Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue) { Stop-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue; Start-Sleep 2 }
    New-Item -ItemType Directory -Force -Path $Target | Out-Null
    foreach ($f in @("Vzaimoraschety.html", "server.py", "katalog.js", "katalog_build.py", "README.md", "uninstall_server.ps1")) {
        $from = Join-Path $Src $f
        if (Test-Path $from) { Copy-Item $from (Join-Path $Target $f) -Force }
    }
    $db = Join-Path $Target "baza.sqlite"
    $oldDb = Join-Path $Src "baza.sqlite"
    if (-not (Test-Path $db) -and (Test-Path $oldDb) -and ($Src -ne $Target)) {
        Copy-Item $oldDb $db
        Write-Host "Перенесена существующая база: $oldDb"
    }
    New-Item -ItemType Directory -Force -Path (Join-Path $Target "Прайсы"), (Join-Path $Target "Копии") | Out-Null

    $busy = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    if ($busy) { Write-Host "Порт $Port уже занят (возможно, открыто окно старого start_server.bat). Закройте его — иначе новый сервер не запустится." -ForegroundColor Yellow }

    # --- 3. Брандмауэр ---
    Step "Открываю порт $Port для компьютеров локальной сети"
    Get-NetFirewallRule -DisplayName "Mobiline Uchet $Port" -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    New-NetFirewallRule -DisplayName "Mobiline Uchet $Port" -Direction Inbound -Protocol TCP -LocalPort $Port -Action Allow -Profile Private, Domain | Out-Null
    $pub = Get-NetConnectionProfile -ErrorAction SilentlyContinue | Where-Object { $_.NetworkCategory -eq "Public" }
    if ($pub) { Write-Host "Внимание: сеть «$($pub[0].Name)» отмечена как общественная — другие компьютеры могут не подключиться. В параметрах Windows сделайте её «Частной»." -ForegroundColor Yellow }

    # --- 4. Автозапуск ---
    Step "Настраиваю автозапуск сервера"
    $taskArgs = "`"$Target\server.py`" --port $Port --db `"$db`" --log `"$Target\server.log`""
    $action = New-ScheduledTaskAction -Execute $pyw -Argument $taskArgs -WorkingDirectory $Target
    $trigger = New-ScheduledTaskTrigger -AtStartup
    $principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
    Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Description "Сервер учёта Mobiline West (порт $Port)" -Force | Out-Null
    Start-ScheduledTask -TaskName $task

    Step "Проверяю, что сервер отвечает"
    $ok = $false
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep 1
        try { if ((Invoke-WebRequest "http://127.0.0.1:$Port/api/ping" -UseBasicParsing -TimeoutSec 3).StatusCode -eq 200) { $ok = $true; break } } catch {}
    }
    if (-not $ok) { Fail "Сервер не ответил. Посмотрите журнал: $Target\server.log" }

    # --- 5. Ярлык и адрес ---
    $ips = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" -and $_.PrefixOrigin -ne "WellKnown" } | Select-Object -ExpandProperty IPAddress
    $desk = [Environment]::GetFolderPath("CommonDesktopDirectory")
    "[InternetShortcut]`r`nURL=http://localhost:$Port/`r`n" | Set-Content -Encoding ASCII (Join-Path $desk "Учёт Mobiline West.url")
    $lines = @("Программа учёта Mobiline West — сервер на компьютере $env:COMPUTERNAME", "", "На этом компьютере:  http://localhost:$Port", "С других компьютеров и телефонов в этой сети:")
    foreach ($ip in $ips) { $lines += "   http://${ip}:$Port" }
    $lines += "   http://$($env:COMPUTERNAME.ToLower()):$Port   (по имени компьютера)"
    $lines += ""
    $lines += "Чтобы адрес не менялся, закрепите IP этого компьютера в настройках роутера (DHCP reservation)."
    $lines += "База: $db    Журнал: $Target\server.log"
    $lines | Set-Content -Encoding UTF8 (Join-Path $desk "Адрес программы учёта.txt")

    # --- сон ---
    Write-Host ""
    $ans = Read-Host "Чтобы сотрудники могли работать, компьютер не должен засыпать. Отключить спящий режим при питании от сети? (Д/Н)"
    if ($ans -match "^(д|y|да|yes)") { $ErrorActionPreference = "Continue"; powercfg /change standby-timeout-ac 0; powercfg /change hibernate-timeout-ac 0; $ErrorActionPreference = "Stop"; Write-Host "Спящий режим отключён." }

    Step "Готово"
    $lines | ForEach-Object { Write-Host $_ }
    Write-Host ""
    Write-Host "Дальше: откройте программу (ярлык на рабочем столе), создайте администратора, затем в Настройках укажите" -ForegroundColor Green
    Write-Host "папку для копий (например $Target\Копии или папку на другом диске), папку прайсов ($Target\Прайсы) и ключ Claude API." -ForegroundColor Green
    Start-Process "http://localhost:$Port/"
    Read-Host "Нажмите Enter, чтобы закрыть"
} catch {
    Fail $_.Exception.Message
}
