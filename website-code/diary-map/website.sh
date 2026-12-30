#!/bin/bash
# Runs on the Pi, started by "Put on the web.bat" on the PC. Gives the diary map a secure web address with Tailscale (free).
# The diary stays on this Pi. Choose 3 to switch the web address off again.
set -euo pipefail
CONF="$HOME/.config/diarymap.env"
[ -f "$CONF" ] || { echo "Run Move to Pi first."; exit 1; }
[ -f "$HOME/diary-map/signin.html" ] || { echo "The Pi has an older version. Run Move to Pi first, then this again."; exit 1; }

echo "Who should be able to reach the sign-in page?"
echo "  1  Only your own devices, with the Tailscale app on them (safest)"
echo "  2  Any web browser that has the address. Your password is then what protects the diary"
echo "  3  Nobody: switch the web address off"
read -rp "Type 1, 2 or 3 and press Enter: " WHO
case "$WHO" in 1|2|3) ;; *) echo "Nothing was changed."; exit 1;; esac

if [ "$WHO" = 3 ]; then
  if command -v tailscale > /dev/null; then sudo tailscale funnel reset; sudo tailscale serve reset; fi
  echo "The web address is off. The map still works at home."
  exit 0
fi

if ! command -v tailscale > /dev/null; then
  echo "Adding Tailscale, from tailscale.com. The Pi's password may be needed."
  GET="$(mktemp)"
  curl -fsSL https://tailscale.com/install.sh -o "$GET"
  sh "$GET"
  rm -f "$GET"
fi
if ! sudo tailscale status > /dev/null 2>&1; then
  echo
  echo "Open the address below on your PC or phone, and make a free Tailscale account or sign in."
  sudo tailscale up --hostname=pi-map
fi

PW="$(sed -n 's/^DIARYMAP_PASSWORD=//p' "$CONF")"
if [ "$WHO" = 2 ] && [ "${#PW}" -lt 16 ]; then
  echo "Anyone could try to guess the password, so it needs to be longer."
  while :; do
    read -rsp "Choose a new map password (letters and numbers, 16 or more): " PW; echo
    [[ "$PW" =~ ^[A-Za-z0-9]{16,}$ ]] && break
    echo "Please use 16 or more letters and numbers. Four or five random words run together work well."
  done
  (umask 077; printf 'DIARYMAP_PASSWORD=%s\n' "$PW" > "$CONF")
  sudo systemctl restart diarymap
fi

echo "If it shows an address to approve, open that address too."
sudo tailscale funnel reset || true
sudo tailscale serve reset || true
if [ "$WHO" = 1 ]; then sudo tailscale serve --bg 8080; else sudo tailscale funnel --bg 8080; fi
echo
sudo tailscale serve status
echo
echo "Your diary map is at the https address above. Sign in with the map password."
if [ "$WHO" = 1 ]; then echo "On your phone or PC, add the Tailscale app and sign in with the same account first."; fi
