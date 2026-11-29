; Voicefork installer (Inno Setup 6). Per-user, no admin. Bundles an embeddable
; Python so users never install Python or touch GitHub. build.ps1 assembles
; build\payload first, then this script packs it into dist\VoiceforkSetup-*.exe.
;
; Compile:  iscc voicefork.iss      (or let build.ps1 do it)
; — Dank (Voicefork)

#define MyAppName "Voicefork"
#ifndef MyAppVersion
  #define MyAppVersion "0.1.5"
#endif
#define MyAppPublisher "Dank (Voicefork)"
#define MyAppURL "https://github.com/Dank-zz/voicefork"
#define MyAppId "{{8F6C2E71-5A2B-4C3D-9E4F-A1B2C3D4E5F6}"
; The branded host: a copy of the embeddable pythonw.exe with Voicefork's icon.
; It lives inside python\ so it finds pythonXX.dll and the ._pth next to it.
#define MyExe "python\Voicefork.exe"
#define MyAumid "voicefork.app"

[Setup]
AppId={#MyAppId}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}/issues
DefaultDirName={localappdata}\Programs\Voicefork
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=dist
OutputBaseFilename=VoiceforkSetup-{#MyAppVersion}
SetupIconFile=build\payload\icon.ico
UninstallDisplayIcon={app}\icon.ico
WizardStyle=modern
Compression=lzma2/ultra64
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "installai"; Description: "Install AI voice support now (downloads ~3 GB; needs internet)"; GroupDescription: "AI voices:"; Flags: unchecked

[Files]
; The whole assembled payload: embeddable Python + site-packages + the app + Voicefork.exe + icon.
Source: "build\payload\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
; Shortcuts point straight at the branded host (no .bat hop), with the app's icon and the
; matching AppUserModelID so the taskbar shows Voicefork, not Python.
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyExe}"; Parameters: "-m voicefork gui"; WorkingDir: "{app}"; IconFilename: "{app}\icon.ico"; AppUserModelID: "{#MyAumid}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyExe}"; Parameters: "-m voicefork gui"; WorkingDir: "{app}"; IconFilename: "{app}\icon.ico"; AppUserModelID: "{#MyAumid}"; Tasks: desktopicon

[Run]
; Optional AI install (torch + RVC deps) into the bundled Python, with GPU/CPU auto-detect.
Filename: "{app}\setup-ai.bat"; Description: "Installing AI voice support"; StatusMsg: "Installing AI voice support (this can take a while)..."; Flags: skipifsilent; Check: WizardIsTaskSelected('installai')
; Offer to launch at the end.
Filename: "{app}\{#MyExe}"; Parameters: "-m voicefork gui"; Description: "Launch {#MyAppName}"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Remove files Python created after install (bytecode, any on-demand installs) so no stragglers.
Type: filesandordirs; Name: "{app}"
