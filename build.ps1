# Builds dist\PrinterHelper-Setup.exe. With -Publish: uploads it as the only GitHub release (old ones removed).
param([switch]$Publish)
Set-Location $PSScriptRoot
$ver = (Select-String -Path ph\__init__.py -Pattern '__version__\s*=\s*"([^"]+)"').Matches[0].Groups[1].Value
Write-Host "Building Printer Helper $ver"

python -m pip install -q -r requirements.txt pyinstaller
if ($LASTEXITCODE) { throw "pip install failed" }
if (!(Test-Path assets\printer.ico)) { python tools\make_icon.py }
python -m PyInstaller PrinterHelper.spec --noconfirm --clean
if ($LASTEXITCODE) { throw "PyInstaller failed" }

$iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
          "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (!$iscc) { throw "Inno Setup 6 not found. Install it: winget install JRSoftware.InnoSetup" }
& $iscc "/DAppVersion=$ver" installer.iss
if ($LASTEXITCODE) { throw "Inno Setup failed" }

if ($Publish) {
    $tag = "v$ver"; $file = "dist\PrinterHelper-Setup.exe"
    gh release view $tag *> $null
    if ($LASTEXITCODE -eq 0) { gh release upload $tag $file --clobber }
    else { gh release create $tag $file --title "Printer Helper $ver" --notes "Printer Helper $ver" --latest }
    if ($LASTEXITCODE) { throw "Release upload failed" }
    gh release list --json tagName --jq '.[].tagName' | Where-Object { $_ -and $_ -ne $tag } |
        ForEach-Object { gh release delete $_ --yes --cleanup-tag }
    $repo = gh repo view --json nameWithOwner --jq .nameWithOwner
    Write-Host "Download: https://github.com/$repo/releases/latest/download/PrinterHelper-Setup.exe"
}
