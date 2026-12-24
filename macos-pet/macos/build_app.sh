#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
APP_NAME="TodayLeftPet"
BUILD_APP="$ROOT_DIR/dist/${APP_NAME}.app"
INSTALL_APP="$HOME/Applications/${APP_NAME}.app"

rm -rf "$BUILD_APP"
mkdir -p "$BUILD_APP/Contents/MacOS" "$BUILD_APP/Contents/Resources/cli"

cp "$ROOT_DIR/macos/Info.plist" "$BUILD_APP/Contents/Info.plist"
cp "$ROOT_DIR/assets"/sheep_*.png "$BUILD_APP/Contents/Resources/"
cp "$ROOT_DIR/cli/today_left_cli.py" "$BUILD_APP/Contents/Resources/cli/"
cp -R "$ROOT_DIR/core" "$BUILD_APP/Contents/Resources/cli/"
find "$BUILD_APP/Contents/Resources/cli" -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true

SDK_PATH="$(xcrun --show-sdk-path 2>/dev/null || true)"
if [ -d "/Library/Developer/CommandLineTools/SDKs/MacOSX15.5.sdk" ] && swiftc --version 2>&1 | grep -q "6.1"; then
  SDK_PATH="/Library/Developer/CommandLineTools/SDKs/MacOSX15.5.sdk"
fi

SDK_ARGS=()
if [ -n "$SDK_PATH" ] && [ -d "$SDK_PATH" ]; then
  SDK_ARGS=(-sdk "$SDK_PATH")
fi

swiftc \
  -O \
  "${SDK_ARGS[@]}" \
  -target "$(uname -m)-apple-macosx14.0" \
  -parse-as-library \
  -framework Cocoa \
  -framework SwiftUI \
  -framework Carbon \
  -o "$BUILD_APP/Contents/MacOS/$APP_NAME" \
  "$ROOT_DIR/macos/Sources/Domain/Models.swift" \
  "$ROOT_DIR/macos/Sources/Services/CLIBridge.swift" \
  "$ROOT_DIR/macos/Sources/Services/MainAppClient.swift" \
  "$ROOT_DIR/macos/Sources/UI/Theme.swift" \
  "$ROOT_DIR/macos/Sources/State/PetViewModel.swift" \
  "$ROOT_DIR/macos/Sources/State/PetBehaviorEngine.swift" \
  "$ROOT_DIR/macos/Sources/UI/PetCanvasView.swift" \
  "$ROOT_DIR/macos/Sources/UI/OverlayViews.swift" \
  "$ROOT_DIR/macos/Sources/UI/BoardCardView.swift" \
  "$ROOT_DIR/macos/Sources/App/AppDelegate.swift"

codesign --force --deep --sign - "$BUILD_APP" >/dev/null 2>&1 || true

mkdir -p "$HOME/Applications"
rm -rf "$INSTALL_APP"
cp -R "$BUILD_APP" "$INSTALL_APP"
echo "Built and installed: $INSTALL_APP"
