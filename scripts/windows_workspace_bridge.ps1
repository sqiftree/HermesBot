<#
.SYNOPSIS
    windows_workspace_bridge.ps1 - Membuka VS Code Windows langsung ke workspace WSL2
.DESCRIPTION
    Dijalankan dari Windows atau dipicu via interop WSL untuk membuka VS Code / Explorer
    pada proyek yang sedang dikerjakan agent.
#>
param(
    [string]$Path = "\\wsl.localhost\Ubuntu\home\vic\hermes-workspace",
    [switch]$ExplorerOnly
)

if ($ExplorerOnly) {
    Write-Host "Membuka Explorer ke: $Path"
    Start-Process explorer.exe -ArgumentList $Path
} else {
    Write-Host "Membuka VS Code ke: $Path"
    code $Path
}
