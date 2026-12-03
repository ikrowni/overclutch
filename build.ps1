# Builds dist\Overclutch.exe and its SHA-256 file. With -Release, also publishes a GitHub release
# (tag v<APP_VERSION from app.py>) that the in-app updater picks up.
#   .\build.ps1
#   .\build.ps1 -Release -Notes "What changed"
param([switch]$Release, [string]$Notes = "")
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$ver = (Select-String -Path app.py -Pattern '^APP_VERSION = "(.+)"').Matches[0].Groups[1].Value
Write-Host "Building Overclutch $ver"

# PyInstaller logs to stderr; Windows PowerShell would treat that as an error, so judge by exit code only
$ErrorActionPreference = "Continue"
pyinstaller --noconfirm --clean --onefile --windowed --name Overclutch `
    --icon "$PSScriptRoot\icon.ico" --add-data "$PSScriptRoot\default_data.json;." `
    --workpath "$PSScriptRoot\build" --specpath "$PSScriptRoot\build" --distpath "$PSScriptRoot\dist" app.py 2>&1 |
    ForEach-Object { "$_" } | Select-Object -Last 3
$ErrorActionPreference = "Stop"
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

$hash = (Get-FileHash dist\Overclutch.exe -Algorithm SHA256).Hash.ToLower()
[IO.File]::WriteAllText("$PSScriptRoot\dist\Overclutch.exe.sha256", $hash)
Write-Host "dist\Overclutch.exe  sha256 $hash"

if ($Release) {
    if (-not $Notes) { $Notes = "Overclutch $ver" }
    gh release create "v$ver" dist\Overclutch.exe dist\Overclutch.exe.sha256 --title "Overclutch $ver" --notes $Notes
    if ($LASTEXITCODE -ne 0) { throw "gh release failed" }
}
