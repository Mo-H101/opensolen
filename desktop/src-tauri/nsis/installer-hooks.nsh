; OpenSolen Desktop NSIS Lifecycle Hooks (M6.1 / M7.1 / SPEC_05 §2, §4)
;
; Safety Invariants:
;   - ZERO deprecated wmic.exe usage
;   - ZERO global taskkill /IM python.exe or node.exe usage
;   - ZERO network access (no curl, no Invoke-WebRequest, no encoded PowerShell)
;   - NEVER deletes %USERPROFILE%\Documents\OpenSolen Workspace or external data_root.json dirs
;   - %LOCALAPPDATA%\${PRODUCTNAME}\ deletion is opt-in ($DeleteAppDataCheckboxState == 1)
;     and strictly skipped when /UPDATE is passed.

!include "FileFunc.nsh"
!include "LogicLib.nsh"

!macro NSIS_HOOK_PREINSTALL
  ; Neutralize Restart Manager race (tauri#16277): poll every 250ms (up to 20s)
  ; until $INSTDIR\OpenSolen.exe and any child processes rooted inside $INSTDIR\ exit.
  ${If} ${FileExists} "$INSTDIR\OpenSolen.exe"
    DetailPrint "Waiting for running OpenSolen processes in $INSTDIR to exit..."
    StrCpy $R0 0
    StrCpy $R1 1
    ${DoWhile} $R0 < 80
      nsExec::ExecToStack 'powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -Command "$$inst = [System.IO.Path]::GetFullPath(\"$INSTDIR\").TrimEnd(\"\\\") + \"\\\"; $$procs = @(Get-CimInstance Win32_Process | Where-Object { $$_.ExecutablePath -and $$_.ExecutablePath.StartsWith($$inst, [System.StringComparison]::OrdinalIgnoreCase) }); if ($$procs.Count -eq 0) { exit 0 } else { exit 1 }"'
      Pop $R1
      Pop $R2
      ${If} $R1 == 0
        ${ExitDo}
      ${EndIf}
      Sleep 250
      IntOp $R0 $R0 + 1
    ${Loop}

    ; Path-scoped fallback: terminate ONLY processes whose ExecutablePath starts with $INSTDIR\
    ${If} $R1 != 0
      DetailPrint "Stopping remaining path-scoped processes under $INSTDIR..."
      nsExec::ExecToLog 'powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -Command "$$inst = [System.IO.Path]::GetFullPath(\"$INSTDIR\").TrimEnd(\"\\\") + \"\\\"; Get-CimInstance Win32_Process | Where-Object { $$_.ExecutablePath -and $$_.ExecutablePath.StartsWith($$inst, [System.StringComparison]::OrdinalIgnoreCase) } | ForEach-Object { Stop-Process -Id $$_.ProcessId -Force -ErrorAction SilentlyContinue }"'
      Pop $R3
      Sleep 500
    ${EndIf}
  ${EndIf}
!macroend

!macro NSIS_HOOK_POSTINSTALL
  ; Atomically unpack bundled POSIX pax runtime.tar into $INSTDIR\runtime
  ; using Windows built-in %WINDIR%\System32\tar.exe ($SYSDIR\tar.exe).
  ${If} ${FileExists} "$INSTDIR\resources\runtime.tar"
    DetailPrint "Extracting OpenSolen embedded runtime..."
    RMDir /r "$INSTDIR\runtime.new"
    CreateDirectory "$INSTDIR\runtime.new"

    nsExec::ExecToLog '"$SYSDIR\tar.exe" -xf "$INSTDIR\resources\runtime.tar" -C "$INSTDIR\runtime.new"'
    Pop $R0

    ${If} $R0 != 0
      RMDir /r "$INSTDIR\runtime.new"
      Abort "Failed to extract embedded runtime archive (tar exit code $R0)."
    ${EndIf}

    ; Verify manifest integrity before swapping into live $INSTDIR\runtime
    ${IfNot} ${FileExists} "$INSTDIR\runtime.new\runtime-manifest.json"
      RMDir /r "$INSTDIR\runtime.new"
      Abort "Embedded runtime verification failed: runtime-manifest.json is missing."
    ${EndIf}

    RMDir /r "$INSTDIR\runtime.old"
    ${If} ${FileExists} "$INSTDIR\runtime\*.*"
      Rename "$INSTDIR\runtime" "$INSTDIR\runtime.old"
    ${EndIf}
    Rename "$INSTDIR\runtime.new" "$INSTDIR\runtime"
    RMDir /r "$INSTDIR\runtime.old"
    Delete "$INSTDIR\resources\runtime.tar"
  ${EndIf}
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  ; No pre-uninstall actions required; app-data cleanup is handled in NSIS_HOOK_POSTUNINSTALL.
!macroend

!macro NSIS_HOOK_POSTUNINSTALL
  ; Skip app-data deletion unconditionally during in-place upgrades (/UPDATE).
  ${GetParameters} $R0
  ClearErrors
  ${GetOptions} $R0 "/UPDATE" $R1
  ${If} ${Errors}
    ; /UPDATE was NOT passed; delete %LOCALAPPDATA%\${PRODUCTNAME} ONLY if the user
    ; explicitly opted in via the unchecked-by-default deleteAppData checkbox.
    ${If} $DeleteAppDataCheckboxState == 1
      ${If} "${PRODUCTNAME}" != ""
        DetailPrint "Removing local app data at $LOCALAPPDATA\${PRODUCTNAME}..."
        RMDir /r "$LOCALAPPDATA\${PRODUCTNAME}"
      ${EndIf}
    ${EndIf}
  ${Else}
    DetailPrint "Upgrade (/UPDATE) detected; preserving local app data."
  ${EndIf}
  ; User Workspace (%USERPROFILE%\Documents\OpenSolen Workspace) and any external
  ; data_root.json folders are NEVER touched on uninstall.
!macroend
