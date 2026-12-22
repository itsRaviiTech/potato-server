#!/usr/bin/env bash
# ============================================================
# Termux:Boot Auto-Start Script for PoTaTO Node 01
# Installed automatically to ~/.termux/boot/00-potato-boot.sh
# ============================================================
set -u

OPS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG_FILE="$OPS_DIR/logs/boot.log"
mkdir -p "$OPS_DIR/logs"

log() {
  printf '[%s] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$1" >> "$LOG_FILE"
}

log "=== Termux:Boot triggered ==="

# 1. Hold CPU wake-lock immediately so Android Doze doesn't sleep the boot sequence
if command -v termux-wake-lock >/dev/null 2>&1; then
  termux-wake-lock || true
  log "Acquired termux-wake-lock"
fi

# 2. Start SSH daemon immediately so remote access works even if Wi-Fi is still settling
if command -v sshd >/dev/null 2>&1; then
  sshd || true
  log "Started sshd"
fi

# 3. Wait up to 35s for Wi-Fi / network route to come online after Android reboot
i=0
while [ "$i" -lt 35 ]; do
  if ping -c 1 -W 1 1.1.1.1 >/dev/null 2>&1 || ping -c 1 -W 1 8.8.8.8 >/dev/null 2>&1; then
    log "Network reachable after ${i}s"
    break
  fi
  sleep 1
  i=$((i + 1))
done

# 4. Launch the self-healing PoTaTO watchdog
"$OPS_DIR/potato-ctl.sh" start >> "$LOG_FILE" 2>&1 || log "potato-ctl start returned non-zero"
log "=== Termux:Boot finished ==="
