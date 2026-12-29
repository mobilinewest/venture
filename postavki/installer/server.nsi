; Установщик сервера «Учёт Mobiline West». Сборка: build.sh (makensis 3.x)
Unicode true
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"
!define APPNAME "Учёт Mobiline West — сервер"
!define REGKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\MobilineUchetServer"
!ifndef VERSION
  !define VERSION "1.0.0"
!endif
Name "${APPNAME}"
OutFile "dist/MobilineUchet-Server-Setup.exe"
InstallDir "C:\MobilineUchet"
InstallDirRegKey HKLM "Software\MobilineUchet\Server" "Dir"
RequestExecutionLevel admin
SetCompressor /SOLID lzma
BrandingText "Mobiline West"
VIProductVersion "${VERSION}.0"
VIAddVersionKey /LANG=1049 "ProductName" "${APPNAME}"
VIAddVersionKey /LANG=1049 "CompanyName" "OOO Mobiline West"
VIAddVersionKey /LANG=1049 "FileDescription" "Установка сервера программы учёта"
VIAddVersionKey /LANG=1049 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=1049 "LegalCopyright" "© 2025–2026 OOO Mobiline West. Все права защищены."

!define MUI_ICON "uchet.ico"
!define MUI_UNICON "uchet.ico"
!define MUI_WELCOMEFINISHPAGE_BITMAP "wizard.bmp"
!define MUI_UNWELCOMEFINISHPAGE_BITMAP "wizard.bmp"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "Установка сервера учёта"
!define MUI_WELCOMEPAGE_TEXT "Этот компьютер станет сервером: на нём будет храниться общая база, а сотрудники будут работать с других компьютеров сети.$\r$\n$\r$\nУстановщик:$\r$\n• при необходимости установит Python (нужен интернет);$\r$\n• настроит запуск сервера при включении компьютера (без окон);$\r$\n• откроет доступ из локальной сети;$\r$\n• создаст ярлык и файл с адресом для сотрудников.$\r$\n$\r$\nЕсли сервер уже установлен, база данных сохранится — обновятся только файлы программы."
!insertmacro MUI_PAGE_WELCOME
!define MUI_LICENSEPAGE_CHECKBOX
!insertmacro MUI_PAGE_LICENSE "build/app/LICENSE.txt"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_TITLE "Сервер установлен"
!define MUI_FINISHPAGE_TEXT "Откройте программу и создайте администратора. На рабочих местах запустите MobilineUchet-Client-Setup.exe — он найдёт сервер сам.$\r$\n$\r$\nАдрес для сотрудников — в файле «Адрес программы учёта» на рабочем столе."
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "Открыть программу учёта"
!define MUI_FINISHPAGE_RUN_FUNCTION OpenApp
!define MUI_FINISHPAGE_SHOWREADME "$INSTDIR\Адрес для сотрудников.txt"
!define MUI_FINISHPAGE_SHOWREADME_TEXT "Показать адрес для сотрудников"
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Russian"

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "Нужна 64-битная Windows 10 или 11." /SD IDOK
    Abort
  ${EndIf}
  SetRegView 64
FunctionEnd

!macro PS ARGS
  ${DisableX64FSRedirection}
  nsExec::ExecToLog /OEM '"$WINDIR\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass ${ARGS}'
  Pop $0
  ${EnableX64FSRedirection}
!macroend

Section "Сервер" SecMain
  SectionIn RO
  SetShellVarContext all
  DetailPrint "Останавливаю прежнюю версию сервера (если была)..."
  ${DisableX64FSRedirection}
  nsExec::Exec '"$WINDIR\System32\schtasks.exe" /End /TN MobilineUchet'
  Pop $0
  ${EnableX64FSRedirection}
  Sleep 1500
  ; закрыть прежний запуск (значок у часов), иначе ярлык будет открывать старую версию
  nsExec::Exec '"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $$_.Name -eq $\'powershell.exe$\' -and $$_.CommandLine -like $\'*Uchet*launch.ps1*$\' -and $$_.CommandLine -notlike $\'*-Find*$\' } | ForEach-Object { Stop-Process -Id $$_.ProcessId -Force }"'
  Pop $0

  SetOutPath "$INSTDIR"
  File "build/app/Vzaimoraschety.html"
  File "build/app/server.py"
  File "build/app/netsec.py"
  File "build/app/tg_prices.py"
  File "build/app/pdf_exact.py"
  File "build/app/oldoffice.py"
  File "build/app/kss_prices.py"
  File "build/app/manifest.webmanifest"
  File "build/app/sw.js"
  File "build/app/icon-180.png"
  File "build/app/icon-192.png"
  File "build/app/icon-512.png"
  File "build/app/katalog.js"
  File "build/app/normy.js"
  File "build/app/katalog_build.py"
  File "build/app/README.md"
  File "build/app/LICENSE.txt"
  File "uchet.ico"
  SetOutPath "$INSTDIR\wheels"
  File "build/wheels/*.whl"
  SetOutPath "$INSTDIR\tools"
  File "configure_server.ps1"
  File "client/launch.ps1"
  File "client/launch.vbs"
  SetOutPath "$INSTDIR"
  CreateDirectory "$INSTDIR\Прайсы"
  CreateDirectory "$INSTDIR\Копии"

  WriteUninstaller "$INSTDIR\uninstall.exe"
  WriteRegStr HKLM "Software\MobilineUchet\Server" "Dir" "$INSTDIR"
  WriteRegStr HKLM "${REGKEY}" "DisplayName" "${APPNAME}"
  WriteRegStr HKLM "${REGKEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKLM "${REGKEY}" "Publisher" "OOO Mobiline West"
  WriteRegStr HKLM "${REGKEY}" "DisplayIcon" "$INSTDIR\uchet.ico"
  WriteRegStr HKLM "${REGKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKLM "${REGKEY}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegDWORD HKLM "${REGKEY}" "NoModify" 1
  WriteRegDWORD HKLM "${REGKEY}" "NoRepair" 1

  DetailPrint "Настраиваю сервер (Python, библиотеки, брандмауэр, автозапуск)..."
  !insertmacro PS '-File "$INSTDIR\tools\configure_server.ps1" -Dir "$INSTDIR" -Port 8090'
  ${If} $0 != 0
    MessageBox MB_ICONEXCLAMATION "Настройка сервера завершилась с ошибкой. Причина указана в списке действий (кнопка «Детали»).$\r$\nИсправьте её и запустите установщик ещё раз — база при этом не пострадает." /SD IDOK
    SetErrorLevel 2
  ${EndIf}

  ; ярлыки «Учёт Mobiline West» (отдельное окно + трей) создаёт configure_server.ps1
  CreateDirectory "$SMPROGRAMS\Учёт Mobiline West"
  CreateShortCut "$SMPROGRAMS\Учёт Mobiline West\Папка сервера (база, копии, прайсы).lnk" "$INSTDIR"
  CreateShortCut "$SMPROGRAMS\Учёт Mobiline West\Прайс-листы поставщиков.lnk" "$INSTDIR\Прайсы"
  CreateShortCut "$SMPROGRAMS\Учёт Mobiline West\Журнал сервера.lnk" "$INSTDIR\server.log"
  CreateShortCut "$SMPROGRAMS\Учёт Mobiline West\Адрес для сотрудников.lnk" "$INSTDIR\Адрес для сотрудников.txt"
  CreateShortCut "$SMPROGRAMS\Учёт Mobiline West\Удалить сервер учёта.lnk" "$INSTDIR\uninstall.exe"

  MessageBox MB_YESNO|MB_ICONQUESTION "Чтобы сотрудники могли работать в любое время, компьютер-сервер не должен уходить в сон.$\r$\n$\r$\nОтключить спящий режим и гибернацию при питании от сети?" /SD IDNO IDNO nosleep
    ${DisableX64FSRedirection}
    nsExec::Exec '"$WINDIR\System32\powercfg.exe" /change standby-timeout-ac 0'
    Pop $0
    nsExec::Exec '"$WINDIR\System32\powercfg.exe" /change hibernate-timeout-ac 0'
    Pop $0
    ${EnableX64FSRedirection}
    DetailPrint "Спящий режим при питании от сети отключён."
  nosleep:
SectionEnd

Function OpenApp
  Exec '"$WINDIR\explorer.exe" "$INSTDIR\tools\launch.vbs"'  ; через проводник — окно откроется от имени пользователя, а не администратора
FunctionEnd

Function un.onInit
  SetRegView 64
FunctionEnd

Section "Uninstall"
  SetShellVarContext all
  DetailPrint "Отключаю автозапуск и правила брандмауэра..."
  !insertmacro PS '-File "$INSTDIR\tools\configure_server.ps1" -Dir "$INSTDIR" -Remove'
  Delete "$INSTDIR\Vzaimoraschety.html"
  Delete "$INSTDIR\server.py"
  Delete "$INSTDIR\netsec.py"
  Delete "$INSTDIR\tg_prices.py"
  Delete "$INSTDIR\pdf_exact.py"
  Delete "$INSTDIR\oldoffice.py"
  Delete "$INSTDIR\kss_prices.py"
  Delete "$INSTDIR\manifest.webmanifest"
  Delete "$INSTDIR\sw.js"
  Delete "$INSTDIR\icon-*.png"
  Delete "$INSTDIR\LICENSE.txt"
  Delete "$INSTDIR\katalog.js"
  Delete "$INSTDIR\normy.js"
  Delete "$INSTDIR\katalog_build.py"
  Delete "$INSTDIR\README.md"
  Delete "$INSTDIR\uchet.ico"
  Delete "$INSTDIR\Адрес для сотрудников.txt"
  RMDir /r "$INSTDIR\wheels"
  RMDir /r "$INSTDIR\tools"
  RMDir /r "$INSTDIR\__pycache__"
  Delete "$DESKTOP\Учёт Mobiline West.url"
  Delete "$DESKTOP\Учёт Mobiline West.lnk"
  Delete "$SMSTARTUP\Учёт Mobiline West.lnk"
  Delete "$DESKTOP\Адрес программы учёта.txt"
  RMDir /r "$SMPROGRAMS\Учёт Mobiline West"
  MessageBox MB_YESNO|MB_ICONEXCLAMATION|MB_DEFBUTTON2 "Удалить также БАЗУ ДАННЫХ (baza.sqlite), копии и папку прайсов?$\r$\n$\r$\nРекомендуем «Нет»: база останется в $INSTDIR, и при повторной установке всё продолжит работать." /SD IDNO IDNO keepdata
    Delete "$INSTDIR\baza.sqlite"
    Delete "$INSTDIR\server.log"
    RMDir /r "$INSTDIR\Копии"
    RMDir /r "$INSTDIR\Прайсы"
    RMDir /r "$INSTDIR\chat_files"
    RMDir /r "$INSTDIR\certs"
  keepdata:
  Delete "$INSTDIR\uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKLM "${REGKEY}"
  DeleteRegKey HKLM "Software\MobilineUchet\Server"
SectionEnd
