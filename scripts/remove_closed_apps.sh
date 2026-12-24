#!/bin/bash
# Removes the closed-source items kuhy picked in foss-audit on 2026-12-24, asks once, then rescans.
#
#   scripts/remove_closed_apps.sh [--dry-run]     (~/.local/bin/remove-closed-apps links here)
#
# --dry-run only shows the list. What is already gone is skipped, so a second run is safe.
# The per-PC caches and leftovers are commands in ~/.cache/foss-audit/remove-190.sh; without it that step is skipped.
set -uo pipefail
apps=(anydesk-bin clion clion-gdb clion-jre clion-lldb hplip-plugin hpuld minecraft-launcher
    oracle-sqldeveloper oracle-sqldeveloper-debug postman-bin spotify teams unityhub-beta
    thorium-browser-bin discord ttf-ubuntu-font-family unrar deluge-gtk)
firmware=(linux-firmware linux-firmware-{amd,amdgpu,atheros,broadcom,cirrus,mediatek,nvidia,other,radeon,realtek,ti})
leftovers="$HOME/.cache/foss-audit/remove-190.sh"
audit="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"

mapfile -t apps < <(pacman -Qq "${apps[@]}" 2>/dev/null)
mapfile -t firmware < <(pacman -Qq "${firmware[@]}" 2>/dev/null)
echo "Apps (${#apps[@]}): ${apps[*]}"
echo "Firmware this laptop does not load (${#firmware[@]}): ${firmware[*]}"
if [[ -f $leftovers ]]; then
    echo "Caches and leftovers: $(grep -cvE '^(#|set |$)' "$leftovers") commands in $leftovers"
else
    echo "Caches and leftovers: none listed on this PC"
fi
if [[ ${1:-} == --dry-run ]]; then
    ((${#apps[@]})) && { echo "--- pacman would remove:"; pacman -Rsp "${apps[@]}"; }
    exit
fi
read -rp "Remove all of this? [y/N] " answer
[[ $answer == [yY]* ]] || { echo "Nothing removed."; exit 1; }

failed=()
((${#apps[@]})) && { sudo pacman -Rns --noconfirm "${apps[@]}" || failed+=(apps); }
if ((${#firmware[@]})); then
    # Marking the Intel firmware as wanted first keeps Wi-Fi, Bluetooth and graphics working.
    if sudo pacman -D --asexplicit linux-firmware-intel; then
        sudo pacman -Rns --noconfirm "${firmware[@]}" || failed+=(firmware)
    else
        failed+=(firmware)
    fi
fi
[[ -f $leftovers ]] && sh "$leftovers" # a leftover that is already gone is fine
pacman -Q linux-firmware-intel || failed+=("linux-firmware-intel is missing, do not reboot")
systemctl --user restart foss-audit.service # rescans on start
(cd "$audit" && .venv/bin/python -m foss_audit.scan) | python3 -c '
import json, sys
items = json.load(sys.stdin)["items"]
print("still unranked in foss-audit:", sum(bool(i.get("unranked")) for i in items))'
((${#failed[@]})) && { printf 'FAILED: %s\n' "${failed[@]}"; exit 1; }
echo "All done."
