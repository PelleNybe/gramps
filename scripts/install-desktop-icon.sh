#!/usr/bin/env bash
# Install a terminal symlink (~/.local/bin/gramps) and a Linux desktop entry
# (~/.local/share/applications/org.gramps_project.Gramps.desktop) so Gramps
# appears in the application launcher and can be pinned to the dock.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
GRAMPS_BIN="${REPO_DIR}/.venv/bin/gramps"
ICON_PATH="${REPO_DIR}/images/gramps.svg"
DESKTOP_DIR="${HOME}/.local/share/applications"
DESKTOP_FILE="${DESKTOP_DIR}/org.gramps_project.Gramps.desktop"
BIN_DIR="${HOME}/.local/bin"

if [ ! -x "${GRAMPS_BIN}" ]; then
    echo "Error: ${GRAMPS_BIN} not found. Run '.venv/bin/pip install --upgrade -r requirements.txt .' first." >&2
    exit 1
fi

mkdir -p "${BIN_DIR}" "${DESKTOP_DIR}"
ln -sf "${GRAMPS_BIN}" "${BIN_DIR}/gramps"

cat <<EOF > "${DESKTOP_FILE}"
[Desktop Entry]
Name=Gramps (PelleNybe Edition)
GenericName=Genealogy System
X-GNOME-FullName=Gramps Genealogy System (PelleNybe Edition)
Comment=Manage genealogical information and search open Swedish & international archives
Exec=${GRAMPS_BIN} %F
Icon=${ICON_PATH}
Terminal=false
Type=Application
StartupNotify=true
StartupWMClass=gramps
Categories=GTK;Office;
Keywords=Genealogy;Family History;Släktforskning;Research;Family Tree;GEDCOM;
MimeType=application/x-gramps;application/x-gedcom;application/x-gramps-package;application/x-gramps-xml;
EOF

chmod 644 "${DESKTOP_FILE}"
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "${DESKTOP_DIR}" 2>/dev/null || true
fi

echo "Installed CLI launcher: ${BIN_DIR}/gramps"
echo "Installed desktop icon: ${DESKTOP_FILE}"
echo "Open the app launcher, search for 'Gramps', and pin it to your dock."
