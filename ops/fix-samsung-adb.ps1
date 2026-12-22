<#
.SYNOPSIS
  Disables Android 12+ Phantom Process Killer and Doze battery limits for Termux
  on a Samsung Galaxy S22 Ultra via ADB from Windows.
.USAGE
  Connect S22 Ultra via USB (or `adb connect <ip>:<port>`) and run:
  powershell -ExecutionPolicy Bypass -File ops\fix-samsung-adb.ps1
#>

$ErrorActionPreference = "Stop"

if (-not (Get-Command adb -ErrorAction SilentlyContinue)) {
    Write-Host "Error: 'adb' is not in PATH. Install Android Platform Tools (winget install Google.PlatformTools)." -ForegroundColor Red
    exit 1
}

Write-Host "[1/4] Checking ADB device..." -ForegroundColor Cyan
adb devices

Write-Host "[2/4] Disabling Android 12+ Phantom Process Killer..." -ForegroundColor Cyan
adb shell "/system/bin/device_config set_sync_disabled_for_tests persistent"
adb shell "/system/bin/device_config put activity_manager max_phantom_processes 2147483647"
adb shell "settings put global settings_enable_monitor_phantom_procs false"

Write-Host "[3/4] Whitelisting Termux packages from Doze..." -ForegroundColor Cyan
adb shell "dumpsys deviceidle whitelist +com.termux"
adb shell "dumpsys deviceidle whitelist +com.termux.boot"
adb shell "dumpsys deviceidle whitelist +com.termux.api"

Write-Host "[4/4] Verifying settings..." -ForegroundColor Cyan
Write-Host -NoNewline "  max_phantom_processes = "
adb shell "/system/bin/device_config get activity_manager max_phantom_processes"
Write-Host -NoNewline "  monitor_phantom_procs = "
adb shell "settings get global settings_enable_monitor_phantom_procs"

Write-Host "`nDone! Phantom Process Killer is disabled across reboots." -ForegroundColor Green
Write-Host "Tip: Also disable Samsung Device Care -> Auto Optimization -> Auto restart." -ForegroundColor Yellow
