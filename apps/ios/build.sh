#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
command -v xcodegen >/dev/null || { echo 'Requires separately installed XcodeGen and Xcode; nothing installed automatically'; exit 2; }
xcodegen generate --spec project.yml
xcodebuild -project CantoneseCaptionIOS.xcodeproj -scheme CantoneseCaptionIOS -sdk iphonesimulator -configuration Debug -derivedDataPath .build CODE_SIGNING_ALLOWED=NO build
