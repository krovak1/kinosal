; Instalátor Kinosálu (NSIS, UTF-8)
Unicode true
!include "MUI2.nsh"
!define APPNAME "Kinosál"
!ifndef VERSION
  !define VERSION "2.7.5"
!endif
Name "${APPNAME}"
OutFile "..\dist\Kinosal-${VERSION}-Setup.exe"
InstallDir "$PROGRAMFILES64\Kinosal"
InstallDirRegKey HKLM "Software\Kinosal" "InstallDir"
RequestExecutionLevel admin
SetCompressor /SOLID lzma
!define MUI_ICON "..\data\kinosal.ico"
!define MUI_UNICON "..\data\kinosal.ico"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\Kinosal.exe"
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Czech"

Section "Kinosál"
  ; Kinosál může běžet schovaný u hodin – ukončit, jinak by nešly přepsat soubory
  nsExec::Exec 'taskkill /F /IM Kinosal.exe'
  Pop $0
  Sleep 1200
  SetOutPath "$INSTDIR"
  File /r "..\dist\Kinosal\*.*"
  WriteUninstaller "$INSTDIR\Odinstalovat.exe"
  CreateShortcut "$DESKTOP\${APPNAME}.lnk" "$INSTDIR\Kinosal.exe"
  CreateDirectory "$SMPROGRAMS\${APPNAME}"
  CreateShortcut "$SMPROGRAMS\${APPNAME}\${APPNAME}.lnk" "$INSTDIR\Kinosal.exe"
  CreateShortcut "$SMPROGRAMS\${APPNAME}\Odinstalovat.lnk" "$INSTDIR\Odinstalovat.exe"
  WriteRegStr HKLM "Software\Kinosal" "InstallDir" "$INSTDIR"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\Kinosal" "DisplayName" "${APPNAME}"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\Kinosal" "DisplayVersion" "${VERSION}"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\Kinosal" "Publisher" "Marek Chromý"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\Kinosal" "DisplayIcon" "$INSTDIR\Kinosal.exe"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\Kinosal" "UninstallString" "$INSTDIR\Odinstalovat.exe"
SectionEnd

Section "Uninstall"
  nsExec::Exec 'taskkill /F /IM Kinosal.exe'
  Pop $0
  Sleep 1200
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "Kinosal"
  Delete "$DESKTOP\${APPNAME}.lnk"
  RMDir /r "$SMPROGRAMS\${APPNAME}"
  RMDir /r "$INSTDIR"
  DeleteRegKey HKLM "Software\Kinosal"
  DeleteRegKey HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\Kinosal"
SectionEnd
