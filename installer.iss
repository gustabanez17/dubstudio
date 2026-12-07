; Dubstudio installer (Inno Setup 6). Built by build.ps1 -Installer:
;   ISCC /DAppVersion=1.0.2 /DSrc=dist\dubstudio installer.iss  ->  dist\Dubstudio-Setup.exe
; Installs per user (no admin) to a short path, so the CUDA DLLs stay under Windows' 260-character limit.
; Her data (%APPDATA%\DubStudio) is never touched by install, update or uninstall.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef Src
  #define Src "dist\dubstudio"
#endif

[Setup]
AppId={{6F3C2A51-9D7E-4B1A-A8C4-D0B5E7F21C93}
AppName=Dubstudio
AppVersion={#AppVersion}
AppVerName=Dubstudio {#AppVersion}
AppPublisher=gustabanez17
AppPublisherURL=https://github.com/gustabanez17/dubstudio
AppSupportURL=https://github.com/gustabanez17/dubstudio/issues
AppUpdatesURL=https://github.com/gustabanez17/dubstudio/releases
DefaultDirName={localappdata}\Programs\Dubstudio
DefaultGroupName=Dubstudio
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=dist
OutputBaseFilename=Dubstudio-Setup
SetupIconFile=ui\img\icon.ico
UninstallDisplayIcon={app}\dubstudio.exe
UninstallDisplayName=Dubstudio
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
LZMANumBlockThreads=4
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "pt"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#Src}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; a reinstall replaces the program files completely (old libraries never mix with new ones)
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\backend"

[Icons]
Name: "{autoprograms}\Dubstudio"; Filename: "{app}\dubstudio.exe"
Name: "{autodesktop}\Dubstudio"; Filename: "{app}\dubstudio.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\dubstudio.exe"; Description: "{cm:LaunchProgram,Dubstudio}"; Flags: nowait postinstall skipifsilent

[Code]
// The app's window needs the Microsoft Edge WebView2 Runtime (already on Windows 11 and most Windows 10 PCs).
function HasWebView2(): Boolean;
var v: String;
begin
  Result :=
    (RegQueryStringValue(HKLM, 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', v) and (v <> '') and (v <> '0.0.0.0')) or
    (RegQueryStringValue(HKCU, 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', v) and (v <> '') and (v <> '0.0.0.0'));
end;

procedure CurStepChanged(CurStep: TSetupStep);
var code: Integer;
begin
  if (CurStep = ssPostInstall) and not HasWebView2() and not WizardSilent() then
    if MsgBox('O Dubstudio precisa do "Microsoft Edge WebView2 Runtime", que não foi encontrado neste PC.' + #13#10 +
              'Abrir a página oficial da Microsoft para baixar (é gratuito)?', mbConfirmation, MB_YESNO) = IDYES then
      ShellExec('open', 'https://developer.microsoft.com/microsoft-edge/webview2/#download-section', '', '', SW_SHOWNORMAL, ewNoWait, code);
end;
