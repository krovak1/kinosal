# Stáhne libmpv-2.dll (64bit) z GitHubu (shinchiro/mpv-winbuild-cmake) a uloží ho vedle programu.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
# vulkan-1.dll: libmpv ji vyzaduje, ale ve Windows je jen s ovladacem graficke karty -> pribalit (Khronos/LunarG, Apache 2.0)
$vk = Join-Path $root "vulkan"
if (-not (Test-Path (Join-Path $vk "vulkan-1.dll"))) {
    Write-Host "Stahuji vulkan-1.dll..."
    $vt = Join-Path $env:TEMP ("kinosal-vk-" + [guid]::NewGuid())
    New-Item -ItemType Directory -Path $vt | Out-Null
    Invoke-WebRequest "https://sdk.lunarg.com/sdk/download/latest/windows/vulkan-runtime-components.zip" -OutFile "$vt\vk.zip" -UseBasicParsing
    Expand-Archive "$vt\vk.zip" "$vt\x"
    $vd = Get-ChildItem "$vt\x" -Recurse -Filter "vulkan-1.dll" | Where-Object { $_.Directory.Name -eq "x64" } | Select-Object -First 1
    if (-not $vd) { throw "vulkan-1.dll se v archivu nenasla." }
    if ((Get-AuthenticodeSignature $vd.FullName).Status -ne "Valid") { throw "vulkan-1.dll nema platny podpis." }
    New-Item -ItemType Directory -Force -Path $vk | Out-Null
    Copy-Item $vd.FullName $vk
    Get-ChildItem "$vt\x" -Recurse -Filter "*License*" | Select-Object -First 1 | Copy-Item -Destination (Join-Path $vk "VulkanRT-License.txt")
    Remove-Item $vt -Recurse -Force
}
$dst = Join-Path $root "libmpv-2.dll"
if (Test-Path $dst) { Write-Host "libmpv-2.dll uz existuje."; exit 0 }
Write-Host "Hledam posledni build libmpv..."
$hdr = @{ "User-Agent" = "Kinosal" }
if ($env:GITHUB_TOKEN) { $hdr["Authorization"] = "Bearer $env:GITHUB_TOKEN" }
$rel = Invoke-RestMethod "https://api.github.com/repos/shinchiro/mpv-winbuild-cmake/releases/latest" -Headers $hdr
$asset = $rel.assets | Where-Object { $_.name -match '^mpv-dev-x86_64-\d.*\.7z$' } | Select-Object -First 1
if (-not $asset) { $asset = $rel.assets | Where-Object { $_.name -match '^mpv-dev-x86_64.*\.7z$' } | Select-Object -First 1 }
if (-not $asset) { throw "Nenalezen balicek mpv-dev." }
$tmp = Join-Path $env:TEMP ("kinosal-mpv-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $tmp | Out-Null
$arch = Join-Path $tmp $asset.name
Write-Host "Stahuji $($asset.name)..."
Invoke-WebRequest $asset.browser_download_url -OutFile $arch -UseBasicParsing
$ok = $false
$7zcmd = Get-Command 7z -ErrorAction SilentlyContinue      # na GitHub runneru je 7-Zip v PATH
if ($7zcmd) { & $7zcmd.Source x $arch "-o$tmp" -y | Out-Null; if ($LASTEXITCODE -eq 0) { $ok = $true } }
if (-not $ok) { try { tar -xf $arch -C $tmp 2>$null; if ($LASTEXITCODE -eq 0) { $ok = $true } } catch {} }
if (-not $ok) {
    $7z = @("$env:ProgramFiles\7-Zip\7z.exe", "${env:ProgramFiles(x86)}\7-Zip\7z.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $7z) {
        Write-Host "Instaluji 7-Zip pres winget..."
        winget install -e --id 7zip.7zip --silent --accept-package-agreements --accept-source-agreements | Out-Null
        $7z = "$env:ProgramFiles\7-Zip\7z.exe"
    }
    & $7z x $arch "-o$tmp" -y | Out-Null
}
$dll = Get-ChildItem $tmp -Recurse -Filter "libmpv-2.dll" | Select-Object -First 1
if (-not $dll) { throw "libmpv-2.dll se v archivu nenasla." }
Copy-Item $dll.FullName $dst
Remove-Item $tmp -Recurse -Force
Write-Host "OK: $dst"
