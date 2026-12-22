#!/usr/bin/env bash
# ============================================================
# Samsung / Android 12-15 Phantom Process Killer & Doze Fix (ADB)
# Works over Linux/macOS USB ADB OR directly inside Termux via
# Wireless Debugging (`pkg install android-tools && adb connect 127.0.0.1:PORT`)
# ============================================================
set -euo pipefail

if ! command -v adb >/dev/null 2>&1; then
  echo "Error: 'adb' not found."
  echo "  - On Termux (Wireless Debugging): pkg install android-tools"
  echo "  - On Windows: run ops/fix-samsung-adb.ps1 instead"
  exit 1
fi

echo "[1/4] Checking connected ADB device..."
adb devices
echo ""

echo "[2/4] Disabling Android 12+ Phantom Process Killer..."
adb shell "/system/bin/device_config set_sync_disabled_for_tests persistent"
adb shell "/system/bin/device_config put activity_manager max_phantom_processes 2147483647"
adb shell "settings put global settings_enable_monitor_phantom_procs false"

echo "[3/4] Whitelisting Termux packages from Android Doze / Battery Optimization..."
adb shell "dumpsys deviceidle whitelist +com.termux" || true
adb shell "dumpsys deviceidle whitelist +com.termux.boot" || true
adb shell "dumpsys deviceidle whitelist +com.termux.api" || true

echo "[4/4] Verifying applied settings..."
echo -n "  max_phantom_processes = "
adb shell "/system/bin/device_config get activity_manager max_phantom_processes"
echo -n "  monitor_phantom_procs = "
adb shell "settings get global settings_enable_monitor_phantom_procs"
echo ""
echo "Done! These settings persist across reboots."
echo "Reminder: Also turn OFF Samsung Device Care -> Auto Optimization -> Auto restart."
