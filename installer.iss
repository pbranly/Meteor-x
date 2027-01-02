#define AppVersion "2027.1.7"
#define AppBuild "2027.01.02.0828"

[Setup]
AppId={{4D2D840A-38E1-5BC7-A286-DA8CF013B99E}
AppName=METEOR-X
AppVersion={#AppVersion}
AppVerName=METEOR-X {#AppVersion} Build {#AppBuild}
DefaultDirName={autopf}\METEOR-X
DefaultGroupName=METEOR-X
UninstallDisplayIcon={app}\METEOR-X.exe
#ifdef AppArm64
ArchitecturesAllowed=arm64
ArchitecturesInstallIn64BitMode=arm64
#else
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
#endif
PrivilegesRequired=lowest
UsePreviousAppDir=yes
OutputDir=dist
#ifdef AppArm64
OutputBaseFilename=meteor-x_{#AppVersion}_win-arm64
#else
OutputBaseFilename=meteor-x_{#AppVersion}_win64
#endif
SetupIconFile=assets\meteor-x.ico
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Files]
Source: "dist\METEOR-X\METEOR-X.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "dist\METEOR-X\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "meteorx.ini"; DestDir: "{app}"; Flags: onlyifdoesntexist; Check: ShouldInstallNewConfig
#ifndef AppArm64
Source: "build\installer-drivers\rtlsdr\rtlsdr.dll"; DestDir: "{app}\drivers\rtlsdr"; Flags: ignoreversion skipifsourcedoesntexist
Source: "build\installer-drivers\airspy\*.dll"; DestDir: "{app}\drivers\airspy"; Flags: ignoreversion
Source: "build\installer-drivers\hackrf\*.dll"; DestDir: "{app}\drivers\hackrf"; Flags: ignoreversion
Source: "build\installer-drivers\zadig\zadig.exe"; DestDir: "{app}\drivers\zadig"; Flags: ignoreversion skipifsourcedoesntexist
Source: "build\installer-drivers\zadig\zadig.ini"; DestDir: "{app}\drivers\zadig"; Flags: onlyifdoesntexist skipifsourcedoesntexist
#endif
Source: "drivers\README.txt"; DestDir: "{app}\drivers"; Flags: ignoreversion
Source: "drivers\rtlsdr\SOURCE.txt"; DestDir: "{app}\drivers\rtlsdr"; Flags: ignoreversion
Source: "drivers\airspy\SOURCE.txt"; DestDir: "{app}\drivers\airspy"; Flags: ignoreversion
Source: "drivers\airspy\LICENSE.md"; DestDir: "{app}\drivers\airspy"; Flags: ignoreversion
Source: "drivers\airspy\LIBUSB_LICENSE.txt"; DestDir: "{app}\drivers\airspy"; Flags: ignoreversion
Source: "drivers\hackrf\SOURCE.txt"; DestDir: "{app}\drivers\hackrf"; Flags: ignoreversion
Source: "drivers\hackrf\LIBUSB_LICENSE.txt"; DestDir: "{app}\drivers\hackrf"; Flags: ignoreversion
Source: "drivers\zadig\SOURCE.txt"; DestDir: "{app}\drivers\zadig"; Flags: ignoreversion
Source: "LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "TUTORIAL.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\METEOR-X"; Filename: "{app}\METEOR-X.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\METEOR-X"; Filename: "{app}\METEOR-X.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\METEOR-X.exe"; Description: "Launch METEOR-X"; Flags: nowait postinstall skipifsilent

[Code]
function ShouldInstallNewConfig: Boolean;
begin
  Result := not FileExists(ExpandConstant('{app}\meteorrx.ini'));
end;
