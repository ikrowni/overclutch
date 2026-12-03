# Builds dist\Overclutch.exe and its SHA-256 file. With -Release, also publishes a GitHub release
# (tag v<APP_VERSION from app.py>) that the in-app updater picks up.
#   .\build.ps1
#   .\build.ps1 -Release -Notes "What changed"
param([switch]$Release, [string]$Notes = "")
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$ver = (Select-String -Path app.py -Pattern '^APP_VERSION = "(.+)"').Matches[0].Groups[1].Value
Write-Host "Building Overclutch $ver"

python -c "import lupa.lua54"
if ($LASTEXITCODE -ne 0) { throw "lupa is missing (pip install lupa), so scripts would not work" }

# PyInstaller logs to stderr; Windows PowerShell would treat that as an error, so judge by exit code only
$ErrorActionPreference = "Continue"
pyinstaller --noconfirm --clean --onefile --windowed --name Overclutch `
    --icon "$PSScriptRoot\icon.ico" --add-data "$PSScriptRoot\default_data.json;." --add-data "$PSScriptRoot\packs\policy.json;." --add-data "$PSScriptRoot\THIRD_PARTY.txt;." `
    --workpath "$PSScriptRoot\build" --specpath "$PSScriptRoot\build" --distpath "$PSScriptRoot\dist" --hidden-import lupa.lua54 --exclude-module lupa.lua51 --exclude-module lupa.lua52 `
    --exclude-module lupa.lua53 --exclude-module lupa.lua55 --exclude-module lupa.luajit20 --exclude-module lupa.luajit21 `
    app.py 2>&1 |
    ForEach-Object { "$_" } | Select-Object -Last 3
$ErrorActionPreference = "Stop"
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

$hash = (Get-FileHash dist\Overclutch.exe -Algorithm SHA256).Hash.ToLower()
[IO.File]::WriteAllText("$PSScriptRoot\dist\Overclutch.exe.sha256", $hash)
# the same program installs itself when its name contains "Setup"
Copy-Item dist\Overclutch.exe dist\Overclutch-Setup.exe -Force
Write-Host "dist\Overclutch.exe  sha256 $hash"

if ($Release) {
    if (-not $Notes) { $Notes = "Overclutch $ver" }
    $files = @("dist\Overclutch-Setup.exe", "dist\Overclutch.exe", "dist\Overclutch.exe.sha256")
    if (Select-String -Path registry.py -Pattern '^PUBLIC_KEY = ".+"' -Quiet) {
        # sign with: minisign -S -m dist\Overclutch.exe   (the updater refuses unsigned files once a key is set)
        $sig = Get-Item dist\Overclutch.exe.minisig -ErrorAction SilentlyContinue
        if (-not $sig -or $sig.LastWriteTime -lt (Get-Item dist\Overclutch.exe).LastWriteTime) { throw "Sign dist\Overclutch.exe first" }
        $files += "dist\Overclutch.exe.minisig"
    }
    gh release create "v$ver" @files --title "Overclutch $ver" --notes $Notes
    if ($LASTEXITCODE -ne 0) { throw "gh release failed" }
}
