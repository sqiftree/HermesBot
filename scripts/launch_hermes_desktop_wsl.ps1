# Jalankan script ini di PowerShell Windows untuk membuka Hermes Desktop
# terhubung langsung ke Hermes Dashboard Backend di Ubuntu WSL2 (http://localhost:9120).
# (Catatan: port 8642 dipakai untuk OpenAI API Server / Telegram Bot, sedangkan 9120 untuk Hermes Desktop.)

param(
    [string]$Distro = "Ubuntu",
    [string]$GatewayUrl = "http://localhost:9120"
)

$ErrorActionPreference = "Stop"

$token = (wsl.exe -d $Distro -- bash -lc "grep -E '^API_SERVER_KEY=' ~/.hermes/.env | head -n1 | cut -d'=' -f2- | tr -d '\r\"'") 2>$null

if ([string]::IsNullOrWhiteSpace($token)) {
    Write-Warning "API_SERVER_KEY tidak ditemukan di ~/.hermes/.env pada WSL distro '$Distro'."
    Write-Host "Pastikan sudah menjalankan scripts/setup_wsl_hermes.sh di WSL Ubuntu terlebih dahulu."
} else {
    $env:HERMES_DESKTOP_REMOTE_TOKEN = $token.Trim()
}

$env:HERMES_DESKTOP_REMOTE_URL = $GatewayUrl

$desktopCandidates = @(
    "$env:LOCALAPPDATA\hermes\bin\hermes-desktop.exe",
    "$env:LOCALAPPDATA\Programs\hermes-desktop\Hermes Desktop.exe",
    "hermes-desktop"
)

$launched = $false
foreach ($candidate in $desktopCandidates) {
    if ($candidate -eq "hermes-desktop") {
        $cmd = Get-Command "hermes-desktop" -ErrorAction SilentlyContinue
        if ($cmd) {
            Start-Process -FilePath $cmd.Source
            $launched = $true
            break
        }
    } elseif (Test-Path $candidate) {
        Start-Process -FilePath $candidate
        $launched = $true
        break
    }
}

if (-not $launched) {
    Write-Host "Environment sudah disiapkan:"
    Write-Host "  HERMES_DESKTOP_REMOTE_URL=$env:HERMES_DESKTOP_REMOTE_URL"
    if ($env:HERMES_DESKTOP_REMOTE_TOKEN) {
        Write-Host "  HERMES_DESKTOP_REMOTE_TOKEN=<terisi dari ~/.hermes/.env>"
    }
    Write-Host "Silakan buka aplikasi Hermes Desktop secara manual atau atur Settings -> Gateways ke $GatewayUrl"
}
