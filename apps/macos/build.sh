#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ "$(uname -s)" != Darwin ]]; then
  printf '%s\n' 'macOS build host required. No SDK installation or runtime launch is attempted.' >&2
  exit 2
fi
command -v swift >/dev/null
command -v xcrun >/dev/null
SDK_VERSION="$(xcrun --sdk macosx --show-sdk-version)"
if [[ "${SDK_VERSION%%.*}" -lt 15 ]]; then
  printf '%s\n' 'An already-installed Xcode16+/macOS15+ SDK is required; deployment remains macOS13.' >&2
  exit 2
fi
export MACOSX_DEPLOYMENT_TARGET=13.0
swift build -c release
BIN_DIR="$(swift build -c release --show-bin-path)"
APP=dist/CantoneseCaptionMac.app
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$BIN_DIR/CantoneseCaptionMac" "$APP/Contents/MacOS/CantoneseCaptionMac"
cp Info.plist "$APP/Contents/Info.plist"
cp permissions.entitlements "$APP/Contents/Resources/permissions.entitlements"
/usr/bin/plutil -lint "$APP/Contents/Info.plist" permissions.entitlements
# Local ad-hoc signature ONLY. No launch, developer signing, notarization or publishing.
/usr/bin/codesign --force --sign - --entitlements permissions.entitlements "$APP"
/usr/bin/codesign --verify --strict --verbose=2 "$APP"
printf '%s\n' 'Local app assembled and ad-hoc signature verified. Distribution/notarization NOT completed.'
