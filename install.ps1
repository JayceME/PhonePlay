# PhoneStage installer. Run it through install.bat.
$ErrorActionPreference = 'Stop'
$here  = $PSScriptRoot
$msys  = 'C:\msys64'
$bash  = "$msys\usr\bin\bash.exe"
$bin   = "$msys\ucrt64\bin"
$app   = Join-Path $env:LOCALAPPDATA 'PhoneStage'

function Step($text) { Write-Host "`n== $text" -ForegroundColor Green }

if (-not (Test-Path "$here\airplay-receiver\uxplay.cpp")) {
    throw 'The airplay-receiver folder is missing. Extract the whole zip first, then run install.bat.'
}

Step '1/5 MSYS2 (the free build tools UxPlay needs)'
if (-not (Test-Path $bash)) {
    winget install --id MSYS2.MSYS2 --exact --source winget
    if (-not (Test-Path $bash)) {
        throw 'MSYS2 did not install to C:\msys64. Install it from https://www.msys2.org, keep the default folder, then run install.bat again.'
    }
}

Step '2/5 Updating MSYS2'
$env:MSYSTEM = 'UCRT64'
# The first update can close itself after updating its own core, so run it twice.
& $bash -lc 'pacman -Syu --noconfirm'
& $bash -lc 'pacman -Syu --noconfirm'
if ($LASTEXITCODE -ne 0) { throw 'MSYS2 could not update. Check your internet connection and try again.' }

Step '3/5 Downloading parts and building UxPlay (the slow bit)'
$src = "$msys\usr\src\phonestage"
if (Test-Path $src) { Remove-Item $src -Recurse -Force }
New-Item $src -ItemType Directory -Force | Out-Null
Copy-Item "$here\airplay-receiver" "$src\airplay-receiver" -Recurse
Copy-Item "$here\build.sh" "$src\build.sh"
& $bash -lc 'bash /usr/src/phonestage/build.sh'
if ($LASTEXITCODE -ne 0) { throw 'The build failed. Copy the red or last few lines above and open an issue on the project page.' }

Step '4/5 Installing PhoneStage and a desktop shortcut'
New-Item $app -ItemType Directory -Force | Out-Null
foreach ($file in 'phonestage.py', 'engine.py', 'ui.html', 'phonestage.ico') {
    Copy-Item "$here\$file" $app -Force
}
$link = (New-Object -ComObject WScript.Shell).CreateShortcut(
    (Join-Path ([Environment]::GetFolderPath('Desktop')) 'PhoneStage.lnk'))
$link.TargetPath = "$bin\pythonw.exe"
$link.Arguments = '"' + (Join-Path $app 'phonestage.py') + '"'
$link.WorkingDirectory = $app
$link.IconLocation = "$app\phonestage.ico"
$link.Save()

Step '5/5 Windows Firewall'
Write-Host 'Windows will ask for permission. This lets devices on your own network reach UxPlay only.'
$rule = "Remove-NetFirewallRule -DisplayName 'PhoneStage' -ErrorAction SilentlyContinue; " +
        "New-NetFirewallRule -DisplayName 'PhoneStage' -Direction Inbound -Action Allow " +
        "-Program '$bin\uxplay.exe' -Profile Any -RemoteAddress LocalSubnet"
try {
    Start-Process powershell -Verb RunAs -Wait -ArgumentList '-NoProfile', '-Command', $rule
} catch {
    Write-Warning 'Firewall step skipped. If your phone cannot see the laptop, run install.bat again and choose Yes.'
}

Write-Host "`nDone. Open PhoneStage from your desktop." -ForegroundColor Green
