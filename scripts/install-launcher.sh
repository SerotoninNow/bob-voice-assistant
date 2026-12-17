#!/usr/bin/env bash
# Add "B.O.B." to the application menu, pointing at this checkout.
# Then pin it: find it in the menu, right-click, "Pin to Task Manager".
#   --autostart     also start B.O.B. when you log in
#   --no-autostart  stop starting it at login
set -e
here="$(cd "$(dirname "$0")" && pwd)"
dest="${XDG_DATA_HOME:-$HOME/.local/share}/applications/bob-voice-assistant.desktop"
mkdir -p "$(dirname "$dest")"
cat > "$dest" <<DESKTOP
[Desktop Entry]
Type=Application
Name=B.O.B.
GenericName=Voice assistant
Comment=Start B.O.B. hands-free (say "hey bobert")
Exec="$here/bob.sh"
Icon=audio-input-microphone
Terminal=false
Categories=Utility;
StartupNotify=false
DESKTOP
chmod +x "$dest"
command -v update-desktop-database >/dev/null && update-desktop-database "$(dirname "$dest")" 2>/dev/null || true
command -v kbuildsycoca6 >/dev/null && kbuildsycoca6 >/dev/null 2>&1 || true
echo "Installed $dest"

autostart="${XDG_CONFIG_HOME:-$HOME/.config}/autostart/bob-voice-assistant.desktop"
case "$1" in
    --autostart)
        mkdir -p "$(dirname "$autostart")"
        # Phase 2: after the desktop (and the audio server) is up.
        sed 's/^StartupNotify=false$/StartupNotify=false\nX-KDE-AutostartPhase=2/' "$dest" > "$autostart"
        echo "B.O.B. will start at login ($autostart)"
        ;;
    --no-autostart)
        rm -f "$autostart"
        echo "B.O.B. will no longer start at login"
        ;;
esac
