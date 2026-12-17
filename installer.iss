; Inno Setup script - built by build.ps1 (passes /DAppVersion=x.y.z)
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{8C4F2E61-3B7A-4D2C-9E1F-5A6B7C8D9E01}
AppName=Printer Helper
AppVersion={#AppVersion}
AppVerName=Printer Helper {#AppVersion}
AppPublisher=Printer Helper
DefaultDirName={autopf}\Printer Helper
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x86compatible x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=dist
OutputBaseFilename=PrinterHelper-Setup
SetupIconFile=assets\printer.ico
UninstallDisplayIcon={app}\PrinterHelper.exe
UninstallDisplayName=Printer Helper
CloseApplications=force
RestartApplications=no
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
MinVersion=10.0

[Files]
; one installer: 64-bit build on 64-bit Windows, 32-bit build on 32-bit Windows
Source: "dist\x64\PrinterHelper\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Check: Is64BitInstallMode
Source: "dist\x86\PrinterHelper\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Check: not Is64BitInstallMode
; "drivers" folder next to the setup (e.g. pendrive backup) is copied in automatically
Source: "{src}\drivers\*"; DestDir: "{app}\drivers"; Flags: external recursesubdirs createallsubdirs skipifsourcedoesntexist onlyifdoesntexist uninsneveruninstall
Source: "sources.json"; DestDir: "{app}"; Flags: onlyifdoesntexist uninsneveruninstall

[Dirs]
Name: "{app}\drivers"; Permissions: users-modify; Flags: uninsneveruninstall
Name: "{commonappdata}\PrinterHelper"; Permissions: users-modify; Flags: uninsneveruninstall

[Registry]
; remembered so "Backup Drivers" can write next to the setup file
Root: HKLM; Subkey: "Software\PrinterHelper"; ValueType: string; ValueName: "SetupDir"; ValueData: "{src}"; Flags: uninsdeletekey; Check: not WizardSilent

[Icons]
Name: "{autoprograms}\Printer Helper"; Filename: "{app}\PrinterHelper.exe"
Name: "{autodesktop}\Printer Helper"; Filename: "{app}\PrinterHelper.exe"

[Run]
Filename: "{app}\PrinterHelper.exe"; Parameters: "--register-task"; Flags: runhidden waituntilterminated; StatusMsg: "Setting up auto-start..."
Filename: "{sys}\schtasks.exe"; Parameters: "/Run /TN ""PrinterHelper"""; Flags: runhidden nowait

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM PrinterHelper.exe"; Flags: runhidden; RunOnceId: "KillApp"
Filename: "{app}\PrinterHelper.exe"; Parameters: "--unregister-task"; Flags: runhidden waituntilterminated; RunOnceId: "DelTask"

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM PrinterHelper.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Sleep(1000);
  Result := '';
end;
