# Builds ONE dist\PrinterHelper-Setup.exe containing 64-bit and 32-bit builds (installer picks the right one).
# With -Publish: uploads it as the only GitHub release (old ones removed).
param([switch]$Publish)
Set-Location $PSScriptRoot
$ver = (Select-String -Path ph\__init__.py -Pattern '__version__\s*=\s*"([^"]+)"').Matches[0].Groups[1].Value
Write-Host "Building Printer Helper $ver"

function Get-Py($tag) {
    foreach ($a in @("-V:$tag", "-$tag")) {
        $exe = & py $a -c "import sys; print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $exe) { return "$exe".Trim() }
    }
    $dir = if ($tag -like "*-32") { "Python312-32" } else { "Python312" }
    $p = "$env:LOCALAPPDATA\Programs\Python\$dir\python.exe"
    if (Test-Path $p) { return $p }
    return $null
}

function Build-Arch($arch, $tag, $wingetArch) {
    $py = Get-Py $tag
    if (!$py) {
        Write-Host "Installing Python $tag ..."
        winget install -e --id Python.Python.3.12 --architecture $wingetArch --silent --accept-package-agreements --accept-source-agreements
        $py = Get-Py $tag
        if (!$py) { throw "Python $tag not found. Install: winget install Python.Python.3.12 --architecture $wingetArch" }
    }
    $venv = ".venv-$arch"
    if (!(Test-Path "$venv\Scripts\python.exe")) { & $py -m venv $venv }
    $vpy = "$venv\Scripts\python.exe"
    & $vpy -m pip install -q -r requirements.txt pyinstaller
    if ($LASTEXITCODE) { throw "pip install failed ($arch)" }
    & $vpy -m PyInstaller PrinterHelper.spec --noconfirm --clean --distpath "dist\$arch" --workpath "build\$arch"
    if ($LASTEXITCODE) { throw "PyInstaller failed ($arch)" }
}

if (!(Test-Path assets\printer.ico)) { python tools\make_icon.py }
Build-Arch "x64" "3.12" "x64"
Build-Arch "x86" "3.12-32" "x86"

$env:PATH = "$env:LOCALAPPDATA\Programs\Inno Setup 6;$env:PATH"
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
