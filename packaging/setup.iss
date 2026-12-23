; Inno Setup — Knock (Headless Python + WinUI 3)
; Preserves legacy AppId=CheneyMsgNotifier so existing installations upgrade
; cleanly in-place, removing legacy binaries and shortcuts.
[Setup]
SourceDir=..
OutputDir=Output
AppName=Knock
AppVersion=1.6.4
AppVerName=Knock 1.6.4
AppPublisher=Cheney
AppComments=A lightweight notification companion for Windows.
AppId=CheneyMsgNotifier
DefaultDirName={autopf}\Knock
DefaultGroupName=Knock
OutputBaseFilename=Knock_v1.6.4_Setup
SetupIconFile=assets\app.ico
UninstallDisplayIcon={app}\Knock.exe
Compression=lzma
SolidCompression=yes
WizardStyle=modern
ShowLanguageDialog=no
LanguageDetectionMethod=uilanguage
DisableDirPage=no
UsePreviousAppDir=yes
CloseApplications=yes
CloseApplicationsFilter=*.exe,*.dll,*.chm
RestartApplications=no
MinVersion=10.0.17763
VersionInfoVersion=1.6.4.0
VersionInfoTextVersion=1.6.4
VersionInfoProductVersion=1.6.4
VersionInfoCompany=Cheney
VersionInfoDescription=Knock Setup
VersionInfoProductName=Knock
VersionInfoOriginalFileName=Knock_v1.6.4_Setup.exe
VersionInfoCopyright=Copyright (C) Cheney

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "zh"; MessagesFile: "compiler:Default.isl,packaging\setup_zh_cn.isl"

[CustomMessages]
en.LaunchKnock=Launch Knock
zh.LaunchKnock=启动 Knock
en.NeedWin64=Knock requires 64-bit Windows.
zh.NeedWin64=Knock 需要 64 位 Windows。
en.VC14PageTitle=Preparing environment
zh.VC14PageTitle=准备安装环境
en.VC14PageDesc=Downloading required Microsoft Visual C++ runtime (License: https://aka.ms/VCRedistLicense). It will install automatically after download.
zh.VC14PageDesc=正在从微软官方下载必要的运行组件（许可条款: https://aka.ms/VCRedistLicense），下载后将自动安装。
en.ReadyRuntimeHeader=Runtime environment:
zh.ReadyRuntimeHeader=运行环境:
en.ReadyRuntimeLine1=Microsoft Visual C++ v14 (x64) Runtime will be downloaded from Microsoft and installed automatically.
zh.ReadyRuntimeLine1=将自动从微软官方下载并安装 Microsoft Visual C++ v14 (x64) 运行库。
en.ReadyRuntimeLine2=Continuing installation indicates acceptance of Microsoft license terms:
zh.ReadyRuntimeLine2=继续安装即表示您知悉并接受微软许可条款:
en.VC14Unattended=Microsoft Visual C++ x64 Runtime is missing. Unattended installation requires installing it in advance.
zh.VC14Unattended=缺少 Microsoft Visual C++ x64 运行库。无人值守安装需要预先安装该组件。
en.VC14DownloadFailed=Could not download or verify the required Microsoft runtime. Check your network and retry, or install manually:
zh.VC14DownloadFailed=无法下载或验证必要的微软运行组件。请检查网络后重试，或手动安装：
en.VC14StartFailed=Could not start the Microsoft runtime installer. Please retry.
zh.VC14StartFailed=无法启动微软运行组件安装程序，请重试。
en.VC14NeedRestart=The Microsoft runtime requires a system restart. Please restart Windows and run Knock Setup again.
zh.VC14NeedRestart=微软运行组件需要重启系统。请重启后重新运行 Knock 安装程序。
en.VC14Incomplete=The Microsoft runtime did not finish installing. Please verify installation and retry.
zh.VC14Incomplete=微软运行组件未完成安装。请确认安装成功后重试。
en.StopAppFailed=Could not close the running Knock instance in this folder. Please close Knock and retry.
zh.StopAppFailed=无法自动关闭当前安装目录下的 Knock。请关闭程序后重试。
en.UninstallDeleteData=Also delete all user data (monitored apps and avatar cache)?
zh.UninstallDeleteData=是否同时删除所有用户数据（包括监控列表和图标缓存）？

[Files]
Source: "dist\Knock\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "licenses\*"; DestDir: "{app}\licenses"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
Type: files; Name: "{app}\_internal\api-ms-win-core-console-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-core-datetime-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-core-debug-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-core-errorhandling-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-core-file-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-core-file-l1-2-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-core-file-l2-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-core-handle-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-core-heap-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-core-interlocked-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-core-libraryloader-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-core-localization-l1-2-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-core-memory-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-core-namedpipe-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-core-processenvironment-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-core-processthreads-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-core-processthreads-l1-1-1.dll"
Type: files; Name: "{app}\_internal\api-ms-win-core-profile-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-core-rtlsupport-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-core-string-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-core-synch-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-core-synch-l1-2-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-core-sysinfo-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-core-timezone-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-core-util-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-crt-conio-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-crt-convert-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-crt-environment-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-crt-filesystem-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-crt-heap-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-crt-locale-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-crt-math-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-crt-process-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-crt-runtime-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-crt-stdio-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-crt-string-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-crt-time-l1-1-0.dll"
Type: files; Name: "{app}\_internal\api-ms-win-crt-utility-l1-1-0.dll"
Type: files; Name: "{app}\_internal\ucrtbase.dll"
Type: files; Name: "{app}\_internal\vcruntime140.dll"
Type: files; Name: "{app}\_internal\vcruntime140_1.dll"
; Clean up legacy product binaries and shortcuts when upgrading from older versions.
Type: files; Name: "{app}\消息通知助手.exe"
Type: filesandordirs; Name: "{app}\_internal\ui_winui\MsgNotifier.UI0"
Type: files; Name: "{autodesktop}\消息通知助手.lnk"
Type: files; Name: "{autoprograms}\消息通知助手.lnk"
Type: files; Name: "{userappdata}\Microsoft\Windows\Start Menu\Programs\Startup\消息通知助手.lnk"

[Icons]
Name: "{autoprograms}\Knock"; Filename: "{app}\Knock.exe"
Name: "{autodesktop}\Knock"; Filename: "{app}\Knock.exe"

[Code]
// Ordinary WinUI/headless builds create a named auto-reset event before their
// singleton mutex. The installer signals it, then waits for the owner to exit.
// Compatible with manual Inno overlays; no PowerShell, no global taskkill.
function OpenEventW(Access: LongWord; Inherit: Boolean; Name: String): LongWord;
  external 'OpenEventW@kernel32.dll stdcall';
function OpenMutexW(Access: LongWord; Inherit: Boolean; Name: String): LongWord;
  external 'OpenMutexW@kernel32.dll stdcall';
function SetEventWin32(Handle: LongWord): LongInt;
  external 'SetEvent@kernel32.dll stdcall';
function CloseHandleWin32(Handle: LongWord): LongInt;
  external 'CloseHandle@kernel32.dll stdcall';

function IsMutexRunning(Name: String): Boolean;
var H: LongWord;
begin
  H := OpenMutexW($00100000, False, Name);
  Result := H <> 0;
  if Result then CloseHandleWin32(H);
end;

function IsHeadlessOwnerRunning(): Boolean;
begin
  Result := IsMutexRunning('Local\Knock_SingleInstance') or
            IsMutexRunning('Local\MsgNotifier_SingleInstance');
end;

function SignalNamedEvent(Name: String): Boolean;
var H: LongWord;
begin
  H := OpenEventW($0002, False, Name);
  Result := H <> 0;
  if Result then begin
    Result := SetEventWin32(H) <> 0;
    CloseHandleWin32(H);
  end;
end;

function SignalHeadlessExit(): Boolean;
var KnockSignalled, LegacySignalled: Boolean;
begin
  KnockSignalled := SignalNamedEvent('Local\Knock_InstallShutdown');
  LegacySignalled := SignalNamedEvent('Local\MsgNotifier_InstallShutdown');
  Result := KnockSignalled or LegacySignalled;
end;

function WaitHeadlessExit(MaxMs: Integer): Boolean;
var i: Integer;
begin
  Result := True;
  for i := 1 to (MaxMs div 250) do begin
    if not IsHeadlessOwnerRunning() then Exit;
    Sleep(250);
  end;
  Result := not IsHeadlessOwnerRunning();
end;

const
  VC14RuntimeSubkey = 'SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64';
  VC14MinimumVersionText = '14.42.34438.0';
  VC14DownloadUrl = 'https://aka.ms/vc14/vc_redist.x64.exe'; // Reference only
  VC14LicenseUrl = 'https://aka.ms/VCRedistLicense';
  VC14PayloadUrl = 'https://download.visualstudio.microsoft.com/download/pr/78d061c5-9ef3-42ab-98ed-3309d1095dc4/9C02C9ED120F671B900E6B9471D890E3B2414117A7E53F4AE2E855466FA2B7C9/VC_redist.x64.exe';
  VC14PayloadSHA256 = '9C02C9ED120F671B900E6B9471D890E3B2414117A7E53F4AE2E855466FA2B7C9';
  VC14PayloadName = 'vc_redist.x64.exe';

var VC14DownloadPage: TDownloadWizardPage;

function HasRequiredVC14Runtime(): Boolean;
var Installed, Major, Minor, Bld, Rbld: Cardinal;
begin
  Result := False;
  if not IsWin64 then Exit;

  if not RegQueryDWordValue(HKLM64, VC14RuntimeSubkey, 'Installed', Installed) then Exit;
  if Installed <> 1 then Exit;
  if not RegQueryDWordValue(HKLM64, VC14RuntimeSubkey, 'Major', Major) then Exit;
  if not RegQueryDWordValue(HKLM64, VC14RuntimeSubkey, 'Minor', Minor) then Exit;
  if not RegQueryDWordValue(HKLM64, VC14RuntimeSubkey, 'Bld', Bld) then Exit;
  if not RegQueryDWordValue(HKLM64, VC14RuntimeSubkey, 'Rbld', Rbld) then Exit;

  Result :=
    (Major > 14) or
    ((Major = 14) and (Minor > 42)) or
    ((Major = 14) and (Minor = 42) and (Bld > 34438)) or
    ((Major = 14) and (Minor = 42) and (Bld = 34438) and (Rbld >= 0));
end;

function InitializeSetup(): Boolean;
begin
  Result := IsWin64;
  if not Result then
    SuppressibleMsgBox(CustomMessage('NeedWin64'), mbCriticalError, MB_OK, IDOK);
end;

procedure InitializeWizard();
begin
  VC14DownloadPage := CreateDownloadPage(CustomMessage('VC14PageTitle'),
    CustomMessage('VC14PageDesc'), nil);
  VC14DownloadPage.ShowBaseNameInsteadOfUrl := True;
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo,
  MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
var S: String;
begin
  S := '';
  if MemoUserInfoInfo <> '' then S := S + MemoUserInfoInfo + NewLine + NewLine;
  if MemoDirInfo <> '' then S := S + MemoDirInfo + NewLine + NewLine;
  if MemoTypeInfo <> '' then S := S + MemoTypeInfo + NewLine + NewLine;
  if MemoComponentsInfo <> '' then S := S + MemoComponentsInfo + NewLine + NewLine;
  if MemoGroupInfo <> '' then S := S + MemoGroupInfo + NewLine + NewLine;
  if MemoTasksInfo <> '' then S := S + MemoTasksInfo + NewLine + NewLine;
  if not HasRequiredVC14Runtime() then
    S := S + CustomMessage('ReadyRuntimeHeader') + NewLine +
      Space + CustomMessage('ReadyRuntimeLine1') + NewLine +
      Space + CustomMessage('ReadyRuntimeLine2') + ' ' + VC14LicenseUrl + NewLine;
  Result := S;
end;

function IsUnattendedInstall(): Boolean;
var I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if SameText(ParamStr(I), '/VERYSILENT') or
       SameText(ParamStr(I), '/SUPPRESSMSGBOXES') then begin
      Result := True;
      Exit;
    end;
end;

function EnsureVC14Runtime(var NeedsRestart: Boolean): String;
var ExitCode: Integer; PayloadPath: String;
begin
  Result := '';
  if HasRequiredVC14Runtime() then Exit;
  if IsUnattendedInstall() then begin
    Result := CustomMessage('VC14Unattended');
    Exit;
  end;
  // Download the pinned Microsoft VC++ x64 payload directly from Microsoft CDN,
  // verify SHA-256, and run /passive /norestart for a hands-free progress UI.
  // The Microsoft license URL is disclosed in UpdateReadyMemo and download page.
  PayloadPath := ExpandConstant('{tmp}\') + VC14PayloadName;
  try
    VC14DownloadPage.Clear;
    VC14DownloadPage.Add(VC14PayloadUrl, VC14PayloadName, VC14PayloadSHA256);
    VC14DownloadPage.Show;
    try
      VC14DownloadPage.Download;
    finally
      VC14DownloadPage.Hide;
    end;
  except
    Log('VC14 download failed: ' + GetExceptionMessage);
    Result := CustomMessage('VC14DownloadFailed') + ' ' + VC14DownloadUrl;
    Exit;
  end;
  if HasRequiredVC14Runtime() then Exit;
  if not Exec(PayloadPath, '/install /passive /norestart', '', SW_SHOWNORMAL,
      ewWaitUntilTerminated, ExitCode) then begin
    Log('VC14 installer could not start: ' + IntToStr(ExitCode));
    Result := CustomMessage('VC14StartFailed');
    Exit;
  end;
  Log('VC14 installer exit code: ' + IntToStr(ExitCode));
  if (ExitCode = 3010) or (ExitCode = 1641) then begin
    NeedsRestart := True;
    Result := CustomMessage('VC14NeedRestart');
    Exit;
  end;
  if (ExitCode <> 0) or (not HasRequiredVC14Runtime()) then begin
    Result := CustomMessage('VC14Incomplete');
    Exit;
  end;
end;

// Fall back only for processes whose full ExecutablePath matches this *exact*
// installation (supporting both Knock and legacy 消息通知助手 upgrades).
// Never taskkill /IM and never terminate another user's copy.
function StopOnlyThisInstallation(): Boolean;
var Locator, Services, Processes, Proc: Variant;
    InstalledPython, LegacyPython, InstalledWinUI, LegacyWinUI, ActualPath: String;
    ExitCode: Variant;
    I: Integer;
begin
  Result := False;
  InstalledPython := ExpandFileName(ExpandConstant('{app}\Knock.exe'));
  LegacyPython := ExpandFileName(ExpandConstant('{app}\消息通知助手.exe'));
  InstalledWinUI := ExpandFileName(ExpandConstant('{app}\_internal\ui_winui\Knock.UI\Knock.UI.exe'));
  LegacyWinUI := ExpandFileName(ExpandConstant('{app}\_internal\ui_winui\MsgNotifier.UI0\MsgNotifier.UI0.exe'));
  try
    Locator := CreateOleObject('WbemScripting.SWbemLocator');
    Services := Locator.ConnectServer('.', 'root\cimv2');
    Processes := Services.ExecQuery(
      'SELECT ProcessId, ExecutablePath FROM Win32_Process WHERE Name = ''Knock.UI.exe'' OR Name = ''MsgNotifier.UI0.exe''');
    // Stop the UI first; then stop the old Python owner.
    for I := 0 to Processes.Count - 1 do begin
      Proc := Processes.ItemIndex(I);
      if not VarIsNull(Proc.ExecutablePath) then begin
        ActualPath := ExpandFileName(String(Proc.ExecutablePath));
        if SameText(ActualPath, InstalledWinUI) or SameText(ActualPath, LegacyWinUI) then begin
          ExitCode := Proc.Terminate(0);
          Log(Format('UI-2D6 scoped close WinUI pid=%s return=%s', [Proc.ProcessId, ExitCode]));
        end;
      end;
    end;
    Processes := Services.ExecQuery(
      'SELECT ProcessId, ExecutablePath FROM Win32_Process WHERE Name = ''Knock.exe'' OR Name = ''消息通知助手.exe''');
    for I := 0 to Processes.Count - 1 do begin
      Proc := Processes.ItemIndex(I);
      if not VarIsNull(Proc.ExecutablePath) then begin
        ActualPath := ExpandFileName(String(Proc.ExecutablePath));
        if SameText(ActualPath, InstalledPython) or SameText(ActualPath, LegacyPython) then begin
          ExitCode := Proc.Terminate(0);
          Log(Format('UI-2D6 scoped close legacy owner pid=%s return=%s', [Proc.ProcessId, ExitCode]));
        end;
      end;
    end;
    Result := True;
  except
    Log('UI-2D6 scoped legacy fallback failed: ' + GetExceptionMessage);
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var Sent, Stopped: Boolean;
begin
  Result := EnsureVC14Runtime(NeedsRestart);
  if Result <> '' then Exit;
  if (not FileExists(ExpandConstant('{app}\Knock.exe'))) and
     (not FileExists(ExpandConstant('{app}\消息通知助手.exe'))) then Exit;
  Sent := SignalHeadlessExit();
  if Sent then begin
    Log('UI-2D6 installer graceful shutdown signalled');
    Stopped := WaitHeadlessExit(15000);
    if Stopped then Exit;
    Log('UI-2D6 graceful shutdown timed out; checking scoped fallback');
  end;
  // Needed only to upgrade binaries released *before* the new event existed
  // or on a genuinely hung older owner. Only exact installed paths are eligible.
  if not StopOnlyThisInstallation() then begin
    Result := CustomMessage('StopAppFailed');
    Exit;
  end;
  Sleep(500);
  // Remaining locks (including third-party antivirus) are handled by Inno RM.
  // Do not bypass Inno lock check and NEVER ignore a remaining write conflict.
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then begin
    // Autostart must be removed even when user opts to KEEP their settings.
    DeleteFile(ExpandConstant('{userappdata}\Microsoft\Windows\Start Menu\Programs\Startup\Knock.lnk'));
    DeleteFile(ExpandConstant('{userappdata}\Microsoft\Windows\Start Menu\Programs\Startup\消息通知助手.lnk'));
    if MsgBox(CustomMessage('UninstallDeleteData'),
              mbConfirmation, MB_YESNO) = IDYES then
      DelTree(ExpandConstant('{userappdata}\Knock'), True, True, True);
  end;
end;

[Run]
Filename: "{app}\Knock.exe"; Description: "{cm:LaunchKnock}"; Flags: nowait postinstall skipifsilent
