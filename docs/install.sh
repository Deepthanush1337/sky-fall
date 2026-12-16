#!/bin/sh
# Install Skyfall, the open-source voice and screen agent, in one line:
#
#   curl -fsSL https://rushmanthnalluri.github.io/sky-fall/install.sh | sh
#
# macOS 14+: downloads Skyfall-macOS.dmg from the latest release of
# https://github.com/rushmanthnalluri/sky-fall, checks it against SHA256SUMS from the same release, copies
# Skyfall.app to /Applications (or ~/Applications when /Applications is not
# writable), clears the download quarantine flag on that app only, and opens it.
# Linux: puts the AppImage in ~/.local/bin/skyfall after the same check.
# Windows: prints the MSI link.
#
# A checksum that is missing or does not match stops the script before
# anything is mounted or installed. It never uses sudo.
#
# Optional settings (environment):
#   SKYFALL_INSTALL_DIR   where Skyfall.app (macOS) or skyfall (Linux) goes
#   SKYFALL_NO_OPEN=1     do not open the app when done
#   SKYFALL_RELEASE_URL   fetch release files from here instead (mirrors, tests)
#   SKYFALL_OS, SKYFALL_ARCH   override uname (tests)
set -eu

REPO='rushmanthnalluri/sky-fall'
DMG_NAME=Skyfall-macOS.dmg
APPIMAGE_NAME=Skyfall-linux-x86_64.AppImage
MSI_NAME=Skyfall-windows-x64.msi
SUMS_NAME=SHA256SUMS

TMP=""
MNT=""
STAGE=""

say() { printf '%s\n' "$*"; }
fail() {
  printf 'error: %s\n' "$*" >&2
  exit 1
}

cleanup() {
  if [ -n "$MNT" ]; then
    hdiutil detach -quiet "$MNT" >/dev/null 2>&1 || hdiutil detach -force -quiet "$MNT" >/dev/null 2>&1 || true
  fi
  if [ -n "$STAGE" ]; then rm -rf "$STAGE"; fi
  if [ -n "$TMP" ]; then rm -rf "$TMP"; fi
}

release_base() {
  if [ -n "${SKYFALL_RELEASE_URL:-}" ]; then
    BASE=${SKYFALL_RELEASE_URL%/}
    return
  fi
  case "$REPO" in
    *'{{'*) fail "this is the unrendered template of the installer; use the one-liner from the README" ;;
  esac
  BASE="https://github.com/$REPO/releases/latest/download"
}

# fetch <url> <file>: HTTPS only (file:// for a local mirror), redirects HTTPS only.
fetch() {
  curl -fsSL --proto '=https,file' --proto-redir '=https' --retry 2 -o "$2" "$1" \
    || fail "could not download $1 (is there a release with this file yet?)"
}

sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | awk '{print $1}'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1" | awk '{print $1}'
  else
    echo "none"
  fi
}

# verify <file> <name>: the file's SHA-256 must equal the line for <name> in SHA256SUMS.
verify() {
  expected=$(awk -v n="$2" '{ f = $2; sub(/^\*/, "", f); if (f == n) { print tolower($1); exit } }' "$TMP/$SUMS_NAME")
  [ -n "$expected" ] || fail "$2 is not listed in $SUMS_NAME; nothing was installed"
  case "$expected" in
    *[!0-9a-f]*) fail "$SUMS_NAME has a malformed line for $2; nothing was installed" ;;
  esac
  [ "${#expected}" -eq 64 ] || fail "$SUMS_NAME has a malformed line for $2; nothing was installed"
  actual=$(sha256_of "$1")
  [ "$actual" != "none" ] || fail "need sha256sum or shasum to check the download; nothing was installed"
  [ "$actual" = "$expected" ] || fail "checksum mismatch for $2 (expected $expected, got $actual); nothing was installed"
  say "Checksum OK ($2)"
}

download_checked() {
  TMP=$(mktemp -d "${TMPDIR:-/tmp}/skyfall-install.XXXXXX")
  say "Downloading $1"
  fetch "$BASE/$SUMS_NAME" "$TMP/$SUMS_NAME"
  fetch "$BASE/$1" "$TMP/$1"
  verify "$TMP/$1" "$1"
}

install_macos() {
  ver=$(sw_vers -productVersion 2>/dev/null || echo 0)
  major=${ver%%.*}
  [ "$major" -ge 14 ] 2>/dev/null || fail "Skyfall needs macOS 14 or newer (this Mac has $ver)."
  command -v hdiutil >/dev/null 2>&1 || fail "hdiutil not found"

  if [ -n "${SKYFALL_INSTALL_DIR:-}" ]; then
    DEST=$SKYFALL_INSTALL_DIR
  elif [ -w /Applications ]; then
    DEST=/Applications
  else
    DEST="$HOME/Applications"
    say "/Applications is not writable for this user, installing to $DEST"
  fi

  download_checked "$DMG_NAME"

  MNT="$TMP/mnt"
  mkdir "$MNT"
  hdiutil attach -nobrowse -readonly -noautoopen -quiet -mountpoint "$MNT" "$TMP/$DMG_NAME" \
    || fail "could not open $DMG_NAME"
  [ -d "$MNT/Skyfall.app" ] || fail "Skyfall.app is not in $DMG_NAME"

  mkdir -p "$DEST" || fail "cannot create $DEST"
  [ -w "$DEST" ] || fail "cannot write to $DEST"
  STAGE="$DEST/.Skyfall.app.installing"
  rm -rf "$STAGE"
  ditto "$MNT/Skyfall.app" "$STAGE" || fail "could not copy Skyfall.app to $DEST"
  hdiutil detach -quiet "$MNT" >/dev/null 2>&1 || hdiutil detach -force -quiet "$MNT" >/dev/null 2>&1 || true
  MNT=""

  if [ -e "$DEST/Skyfall.app" ]; then
    rm -rf "$DEST/Skyfall.app" || fail "could not replace $DEST/Skyfall.app"
  fi
  mv "$STAGE" "$DEST/Skyfall.app" || fail "could not move Skyfall.app into $DEST"
  STAGE=""
  # Only this app, and only after its checksum matched.
  xattr -dr com.apple.quarantine "$DEST/Skyfall.app" 2>/dev/null || true
  say "Installed $DEST/Skyfall.app"

  if pgrep -x Skyfall >/dev/null 2>&1; then
    say "Skyfall is running: quit it from the menu bar and open it again to use this version."
  fi
  if [ "${SKYFALL_NO_OPEN:-0}" != 1 ]; then
    open "$DEST/Skyfall.app" || say "Open it from $DEST."
  fi
}

install_linux() {
  arch=${SKYFALL_ARCH:-$(uname -m)}
  case "$arch" in
    x86_64 | amd64) ;;
    *) fail "the Linux build is for x86_64; this machine is $arch" ;;
  esac
  DEST=${SKYFALL_INSTALL_DIR:-"$HOME/.local/bin"}

  download_checked "$APPIMAGE_NAME"

  mkdir -p "$DEST" || fail "cannot create $DEST"
  chmod 755 "$TMP/$APPIMAGE_NAME"
  mv "$TMP/$APPIMAGE_NAME" "$DEST/skyfall" || fail "could not write $DEST/skyfall"
  say "Installed $DEST/skyfall"
  case ":$PATH:" in
    *":$DEST:"*) say "Run: skyfall" ;;
    *) say "Run: $DEST/skyfall (or add $DEST to your PATH)" ;;
  esac
}

main() {
  trap cleanup EXIT
  trap 'exit 130' INT TERM
  command -v curl >/dev/null 2>&1 || fail "curl not found"
  release_base
  os=${SKYFALL_OS:-$(uname -s)}
  case "$os" in
    Darwin | darwin) install_macos ;;
    Linux | linux) install_linux ;;
    MINGW* | MSYS* | CYGWIN* | Windows* | windows)
      say "On Windows, download and run the installer:"
      say "  $BASE/$MSI_NAME"
      say "Check it against $BASE/$SUMS_NAME"
      ;;
    *) fail "no Skyfall build for $os" ;;
  esac
}

# Everything runs from here, so a download cut short by the network runs nothing.
main "$@"
