#Requires -Version 5.1
# KTTV setup USB maker launcher (Windows 10/11 x64).
#
#   irm @LATEST@/KttvUsb.ps1 | iex
#
# 1. Download the pinned Python (about 30 MB) and the app (kttv-usb.pyz) into %TEMP%\kttv-usb (SHA-256 checked).
# 2. Open the window without a console (pythonw.exe) and return. Output goes to gui.log and gui.err.log there.
#
# This file is a template: pack.py fills in the @...@ parts. ASCII only, so it needs no BOM under irm | iex:
# Korean messages are stored as base64 (see K).
# Environment: KTTV_USB_BASE (use this URL instead of the release, file:// allowed), KTTV_USB_TEMP (temp folder),
#   KTTV_USB_NO_GUI=1 (prepare only, no window)

function Start-KttvUsb {
    $ErrorActionPreference = 'Stop'
    $ProgressPreference = 'SilentlyContinue'
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    function K([string]$b) { [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($b)) }
    function Get-Sha([string]$Path) { (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant() }
    function Get-Pinned([string]$Url, [string]$Path, [string]$Sha) {
        try { (New-Object Net.WebClient).DownloadFile($Url, "$Path.part") }
        catch { throw ((K '67Cb7KeAIOuqu+2WiOyWtOyalDogezB9') -f $Url) }
        if ((Get-Sha "$Path.part") -ne $Sha) {
            Remove-Item -LiteralPath "$Path.part" -Force
            throw ((K '67Cb7J2AIO2MjOydvOydmCBTSEEtMjU27J20IOuLrOudvOyalC4g64uk7IucIOyLpO2Wie2VtCDso7zshLjsmpQ6IHswfQ==') -f $Url)
        }
        Move-Item -LiteralPath "$Path.part" -Destination $Path -Force
    }

    $base = if ($env:KTTV_USB_BASE) { $env:KTTV_USB_BASE } else { '@BASE@' }
    $appSha = '@APP_SHA@'; $pyVersion = '@PY_VERSION@'; $pyUrl = '@PY_URL_windows-x64@'; $pySha = '@PY_SHA_windows-x64@'
    # Windows 11 on ARM64 runs x64 programs through emulation. 32-bit Windows is not supported.
    if (-not [Environment]::Is64BitOperatingSystem) { throw (K 'NjTruYTtirggV2luZG93c+yXkOyEnOunjCDrj4zslYTsmpQu') }
    $root = if ($env:KTTV_USB_TEMP) { $env:KTTV_USB_TEMP } else { Join-Path ([IO.Path]::GetTempPath()) 'kttv-usb' }
    [void][IO.Directory]::CreateDirectory($root)
    $pyHome = Join-Path $root "python-$pyVersion"
    $marker = Join-Path $pyHome '.sha256'
    if (-not ((Test-Path -LiteralPath $marker) -and ((Get-Content -LiteralPath $marker -Raw).Trim() -eq $pySha))) {
        Write-Host (K 'UHl0aG9u7J2EIOuwm+qzoCDsnojslrTsmpQgKOyVvSAzMCBNQiku')
        $archive = Join-Path $root 'python.tar.gz'
        $unpack = Join-Path $root 'unpack'
        Get-Pinned $pyUrl $archive $pySha
        foreach ($old in $pyHome, $unpack) { if (Test-Path -LiteralPath $old) { Remove-Item -LiteralPath $old -Recurse -Force } }
        [void][IO.Directory]::CreateDirectory($unpack)
        # tar.exe is included since Windows 10 1803.
        & "$env:SystemRoot\System32\tar.exe" -xzf $archive -C $unpack
        if ($LASTEXITCODE -ne 0) { throw (K 'UHl0aG9u7J2EIO2SgOyngCDrqrvtlojslrTsmpQu') }
        [IO.File]::WriteAllText((Join-Path (Join-Path $unpack 'python') '.sha256'), "$pySha`n")
        Move-Item -LiteralPath (Join-Path $unpack 'python') -Destination $pyHome
        Remove-Item -LiteralPath $unpack, $archive -Recurse -Force
    }
    $app = Join-Path $root 'kttv-usb.pyz'
    if (-not ((Test-Path -LiteralPath $app) -and ((Get-Sha $app) -eq $appSha))) { Get-Pinned "$base/kttv-usb.pyz" $app $appSha }

    if ($env:KTTV_USB_NO_GUI -eq '1') { Write-Host (K '7KSA67mE7ZaI7Ja07JqULiDssL3snYAg652E7Jqw7KeAIOyViuyVhOyalC4='); return }
    # KTTV_USB_BASE reaches the app only when the user set it. Otherwise the app looks up the latest release.
    $before = $env:KTTV_USB_TEMP
    $env:KTTV_USB_TEMP = $root
    try {
        Start-Process -FilePath (Join-Path $pyHome 'pythonw.exe') -ArgumentList "`"$app`"" -WorkingDirectory $root `
            -RedirectStandardOutput (Join-Path $root 'gui.log') -RedirectStandardError (Join-Path $root 'gui.err.log')
    } finally { $env:KTTV_USB_TEMP = $before }
    Write-Host ((K '7LC97J2EIOudhOyboOyWtOyalC4g7J20IOywveydgCDri6vslYTrj4Qg64+87JqULiAo6riw66GdOiB7MH0p') -f (Join-Path $root 'gui.log'))
}
try { Start-KttvUsb } catch { Write-Host $_.Exception.Message -ForegroundColor Red }
