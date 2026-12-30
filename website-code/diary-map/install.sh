#!/bin/bash
# Runs on the Pi. "Move to Pi.bat" on the PC copies the program over and starts this.
# Starts the diary map now and at every boot, on port 8080, behind a password you choose.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
HOME_DIR="$HOME/diary-map"
CONF="$HOME/.config/diarymap.env"
UNIT=/etc/systemd/system/diarymap.service

python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' || { echo "Needs Python 3.9 or newer"; exit 1; }
echo "Checking the program on this Pi..."
(cd "$HERE" && python3 -B -m unittest -q)

# The programs that read pictures and PDFs, from the Pi's own software store.
MISSING=
for P in tesseract pdftoppm pdftotext pdfinfo; do command -v "$P" > /dev/null || MISSING=yes; done
python3 -c 'import PIL' 2> /dev/null || MISSING=yes
if [ -n "$MISSING" ]; then
  echo "Adding the programs that read pictures and PDFs. The Pi's password may be needed."
  sudo apt-get update || true
  sudo apt-get install -y tesseract-ocr poppler-utils python3-pil || echo "They could not be added. The map still works."
fi
command -v heif-convert > /dev/null || sudo apt-get install -y libheif-examples || echo "iPhone HEIC pictures will not be read on this Pi."
echo "Checking that this Pi can read pictures and PDFs..."
(cd "$HERE" && python3 -B app.py --test-reading) || echo "Part of the reading does not work yet. Please send Claude the lines above."

if [ -f "$UNIT" ]; then sudo systemctl stop diarymap; fi
if ss -ltn | grep -q ':8080 '; then
  echo "Something else on this Pi already uses port 8080, so nothing was changed."
  if [ -f "$UNIT" ]; then sudo systemctl start diarymap; fi
  exit 1
fi

if [ "$HERE" != "$HOME_DIR" ]; then
  if [ -e "$HOME_DIR" ]; then
    OLD="$HOME_DIR.old-$(date +%Y%m%d-%H%M%S)"
    mv "$HOME_DIR" "$OLD"
    echo "The copy that was here is kept in $OLD"
    if [ -f "$OLD/diary.db" ]; then
      echo "The Pi already has its own map."
      python3 -B "$HERE/compare.py" "$OLD/diary.db" "$HERE/diary.db" || true
      read -rp "Press Enter to keep the Pi's map, or type pc to use the map from the PC instead: " WHICH || WHICH=""
      if [ "$WHICH" != "pc" ]; then
        rm -rf "$HERE/diary.db" "$HERE/previews"
        cp -a "$OLD/diary.db" "$HERE/"
        if [ -d "$OLD/previews" ]; then cp -a "$OLD/previews" "$HERE/"; fi
      fi
    fi
  fi
  mv "$HERE" "$HOME_DIR"
  cd "$HOME_DIR"
fi
chmod -R go-rwx "$HOME_DIR"
mkdir -p -m 700 "$HOME/Diary files"

if [ ! -f "$CONF" ]; then
  while :; do
    read -rsp "Choose a password for the diary map (letters and numbers, 10 or more): " PW; echo
    [[ "$PW" =~ ^[A-Za-z0-9]{10,}$ ]] && break
    echo "Please use 10 or more letters and numbers."
  done
  mkdir -p "$(dirname "$CONF")"
  (umask 077; printf 'DIARYMAP_PASSWORD=%s\n' "$PW" > "$CONF")
fi

sudo tee "$UNIT" > /dev/null <<EOF
[Unit]
Description=Diary map
After=network.target

[Service]
User=$(id -un)
WorkingDirectory=$HOME_DIR
EnvironmentFile=$CONF
ExecStart=/usr/bin/python3 $HOME_DIR/app.py --host 0.0.0.0 --port 8080
Restart=on-failure
Nice=10
OOMScoreAdjust=500
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable diarymap
sudo systemctl restart diarymap

for _ in $(seq 60); do  # the first start can take a while if place names have to be loaded
  if ss -ltn | grep -q ':8080 '; then
    echo
    # A folder on the Pi's own desktop, to show it is finished: a shortcut to the map, and the folder for new files.
    DESK="$(xdg-user-dir DESKTOP 2> /dev/null || true)"
    if [ -z "$DESK" ] || [ "$DESK" = "$HOME" ]; then DESK="$HOME/Desktop"; fi
    mkdir -p "$DESK/Diary map"
    ln -sfn "$HOME/Diary files" "$DESK/Diary map/Diary files"
    printf '[Desktop Entry]\nType=Application\nName=Open diary map\nExec=xdg-open http://localhost:8080\nIcon=web-browser\nTerminal=false\n' > "$DESK/Diary map/Open diary map.desktop"
    chmod +x "$DESK/Diary map/Open diary map.desktop"
    echo "There is now a 'Diary map' folder on the Pi's desktop."
    echo "The diary map is running. Open http://$(hostname).local:8080"
    echo "or http://$(hostname -I | cut -d' ' -f1):8080"
    echo "Sign in with the map password you chose."
    exit 0
  fi
  sleep 2
done
echo "It did not start. This is what the Pi says:"
sudo systemctl status diarymap --no-pager || true
exit 1
