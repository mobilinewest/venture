; Установщик рабочего места «Учёт Mobiline West». Права администратора не нужны. Сборка: build.sh
Unicode true
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "nsDialogs.nsh"
!include "StrFunc.nsh"
${StrTrimNewLines}
!define APPNAME "Учёт Mobiline West"
!define REGKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\MobilineUchetClient"
!ifndef VERSION
  !define VERSION "1.0.0"
!endif
Name "${APPNAME}"
OutFile "dist/MobilineUchet-Client-Setup.exe"
InstallDir "$LOCALAPPDATA\MobilineUchet"
RequestExecutionLevel user
SetCompressor /SOLID lzma
BrandingText "Mobiline West"
VIProductVersion "${VERSION}.0"
VIAddVersionKey /LANG=1049 "ProductName" "${APPNAME}"
VIAddVersionKey /LANG=1049 "CompanyName" "OOO Mobiline West"
VIAddVersionKey /LANG=1049 "FileDescription" "Установка программы учёта на рабочее место"
VIAddVersionKey /LANG=1049 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=1049 "LegalCopyright" "© 2025–2026 OOO Mobiline West. Все права защищены."

!define MUI_ICON "uchet.ico"
!define MUI_UNICON "uchet.ico"
!define MUI_WELCOMEFINISHPAGE_BITMAP "wizard.bmp"
!define MUI_UNWELCOMEFINISHPAGE_BITMAP "wizard.bmp"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "Установка программы учёта"
!define MUI_WELCOMEPAGE_TEXT "Программа будет подключаться к серверу учёта в вашей локальной сети — все сотрудники работают в одной базе.$\r$\n$\r$\nУстановщик сам найдёт сервер, создаст ярлык «Учёт Mobiline West» на рабочем столе и в меню «Пуск». Программа открывается отдельным окном, как обычное приложение.$\r$\n$\r$\nПрава администратора не нужны."
!insertmacro MUI_PAGE_WELCOME
!define MUI_LICENSEPAGE_CHECKBOX
!insertmacro MUI_PAGE_LICENSE "build/app/LICENSE.txt"
Page custom ServerPage ServerLeave
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_TITLE "Готово"
!define MUI_FINISHPAGE_TEXT "Ярлык «Учёт Mobiline West» — на рабочем столе. Если адрес сервера изменится, программа найдёт его заново сама."
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "Запустить программу учёта"
!define MUI_FINISHPAGE_RUN_FUNCTION RunApp
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Russian"

Var Dlg
Var UrlBox
Var StatusLbl
Var Url
Var Searched

Function .onInit
  InitPluginsDir
  File "/oname=$PLUGINSDIR\launch.ps1" "client/launch.ps1"
FunctionEnd

Function Discover
  ${NSD_SetText} $StatusLbl "Ищу сервер учёта в локальной сети..."
  nsExec::ExecToStack '"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "$PLUGINSDIR\launch.ps1" -Find'
  Pop $0
  Pop $1
  ${StrTrimNewLines} $1 $1
  StrCpy $2 $1 4
  ${If} $2 == "http"
    StrCpy $Url $1
    ${NSD_SetText} $UrlBox $Url
    ${NSD_SetText} $StatusLbl "Сервер найден: $Url$\r$\nНажмите «Далее»."
  ${Else}
    ${NSD_SetText} $StatusLbl "Сервер не найден автоматически. Проверьте, что компьютер-сервер включён и находится в той же сети, и нажмите «Найти снова» — или введите адрес вручную (например 192.168.1.10; он есть в файле «Адрес программы учёта» на рабочем столе сервера).$\r$\nМожно оставить поле пустым — программа спросит адрес при первом запуске."
  ${EndIf}
FunctionEnd

Function OnFind
  Pop $0
  Call Discover
FunctionEnd

Function ServerPage
  !insertmacro MUI_HEADER_TEXT "Сервер учёта" "Компьютер, на котором хранится общая база"
  nsDialogs::Create 1018
  Pop $Dlg
  ${NSD_CreateLabel} 0 0 100% 12u "Адрес сервера:"
  Pop $0
  ${NSD_CreateText} 0 14u 72% 13u "$Url"
  Pop $UrlBox
  ${NSD_CreateButton} 74% 13u 26% 15u "Найти снова"
  Pop $0
  ${NSD_OnClick} $0 OnFind
  ${NSD_CreateLabel} 0 38u 100% 70u ""
  Pop $StatusLbl
  ${If} $Searched != "1"
    StrCpy $Searched "1"
    Call Discover
  ${ElseIf} $Url != ""
    ${NSD_SetText} $StatusLbl "Сервер: $Url"
  ${EndIf}
  nsDialogs::Show
FunctionEnd

Function ServerLeave
  ${NSD_GetText} $UrlBox $Url
FunctionEnd

Section "Программа учёта (подключение к серверу)" SecMain
  SectionIn RO
  ; закрыть прежний запуск (значок у часов), иначе ярлык будет открывать старую версию
  nsExec::Exec '"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $$_.Name -eq $\'powershell.exe$\' -and $$_.CommandLine -like $\'*Uchet*launch.ps1*$\' -and $$_.CommandLine -notlike $\'*-Find*$\' } | ForEach-Object { Stop-Process -Id $$_.ProcessId -Force }"'
  Pop $0
  SetOutPath "$INSTDIR"
  File "client/launch.ps1"
  File "client/launch.vbs"
  File "build/app/LICENSE.txt"
  File "uchet.ico"
  WriteINIStr "$INSTDIR\client.ini" "server" "url" "$Url"
  CreateDirectory "$SMPROGRAMS\Учёт Mobiline West"
  CreateShortCut "$SMPROGRAMS\Учёт Mobiline West\Учёт Mobiline West.lnk" "$SYSDIR\wscript.exe" '"$INSTDIR\launch.vbs"' "$INSTDIR\uchet.ico" 0 SW_SHOWNORMAL "" "Программа учёта Mobiline West"
  CreateShortCut "$SMPROGRAMS\Учёт Mobiline West\Сменить адрес сервера.lnk" "$SYSDIR\wscript.exe" '"$INSTDIR\launch.vbs" /change' "$INSTDIR\uchet.ico" 0
  CreateShortCut "$SMPROGRAMS\Учёт Mobiline West\Удалить программу учёта.lnk" "$INSTDIR\uninstall.exe"
  WriteUninstaller "$INSTDIR\uninstall.exe"
  WriteRegStr HKCU "${REGKEY}" "DisplayName" "${APPNAME}"
  WriteRegStr HKCU "${REGKEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${REGKEY}" "Publisher" "OOO Mobiline West"
  WriteRegStr HKCU "${REGKEY}" "DisplayIcon" "$INSTDIR\uchet.ico"
  WriteRegStr HKCU "${REGKEY}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegDWORD HKCU "${REGKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${REGKEY}" "NoRepair" 1
SectionEnd

Section "Ярлык на рабочем столе" SecDesk
  CreateShortCut "$DESKTOP\Учёт Mobiline West.lnk" "$SYSDIR\wscript.exe" '"$INSTDIR\launch.vbs"' "$INSTDIR\uchet.ico" 0 SW_SHOWNORMAL "" "Программа учёта Mobiline West"
SectionEnd

Section "Запускать при входе в Windows (в трее)" SecAuto
  CreateShortCut "$SMSTARTUP\Учёт Mobiline West.lnk" "$SYSDIR\wscript.exe" '"$INSTDIR\launch.vbs" /tray' "$INSTDIR\uchet.ico" 0 SW_SHOWNORMAL "" "Программа учёта Mobiline West (в трее)"
SectionEnd

Section /o "Офлайн-версия (работа без сервера, отдельная база на этом компьютере)" SecOffline
  SetOutPath "$INSTDIR\offline"
  File "build/app/Vzaimoraschety.html"
  File "build/app/katalog.js"
  File "build/app/normy.js"
  CreateShortCut "$SMPROGRAMS\Учёт Mobiline West\Учёт — офлайн (без сервера).lnk" "$INSTDIR\offline\Vzaimoraschety.html" "" "$INSTDIR\uchet.ico" 0
SectionEnd

!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${SecMain} "Ярлык в меню «Пуск». Программа открывается отдельным окном и работает с общей базой на сервере."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecAuto} "Программа запускается при входе в Windows свёрнутой в трей — сообщения чата и напоминания приходят сразу."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecDesk} "Ярлык «Учёт Mobiline West» на рабочем столе."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecOffline} "Копия программы для работы без сети (например, на выезде). Её данные хранятся только на этом компьютере и с сервером не объединяются."
!insertmacro MUI_FUNCTION_DESCRIPTION_END

Function RunApp
  Exec '"$SYSDIR\wscript.exe" "$INSTDIR\launch.vbs"'
FunctionEnd

Section "Uninstall"
  Delete "$DESKTOP\Учёт Mobiline West.lnk"
  Delete "$SMSTARTUP\Учёт Mobiline West.lnk"
  Delete "$INSTDIR\LICENSE.txt"
  RMDir /r "$SMPROGRAMS\Учёт Mobiline West"
  RMDir /r "$INSTDIR\offline"
  Delete "$INSTDIR\launch.ps1"
  Delete "$INSTDIR\launch.vbs"
  Delete "$INSTDIR\uchet.ico"
  Delete "$INSTDIR\client.ini"
  Delete "$INSTDIR\uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${REGKEY}"
SectionEnd
