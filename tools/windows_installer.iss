[Setup]
AppId={#EditionAppId}
AppName={#EditionAppName}
AppVersion={#ReleaseVersion}
DefaultDirName={localappdata}\Programs\{#EditionFolder}
DisableWelcomePage=no
DisableDirPage=no
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
WizardStyle=modern
UninstallDisplayIcon={app}\{#ExeName}
SetupIconFile={#SetupIconPath}

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

Name: "english"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "{#FrozenDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
#ifdef IncludePublicLicense
Source: "..\LICENSE"; DestDir: "{app}"
Source: "..\AVISO-DE-USO.md"; DestDir: "{app}"
Source: "..\AVISOS-DE-TERCEROS.md"; DestDir: "{app}"
#endif

[Icons]
Name: "{autoprograms}\{#EditionShortcut}"; Filename: "{app}\{#ExeName}"; WorkingDir: "{app}"

[Run]
Filename: "{app}\{#ExeName}"; Description: "{cm:LaunchProgram,{#EditionAppName}}"; Flags: nowait postinstall skipifsilent
