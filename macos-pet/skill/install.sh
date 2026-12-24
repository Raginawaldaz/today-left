#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
SKILL_DIR="$HOME/.agents/skills/today-left"
SCRIPTS_DIR="$SKILL_DIR/scripts"

echo "[1/4] Installing cross-agent Skill to $SKILL_DIR ..."
mkdir -p "$SCRIPTS_DIR"
cp "$ROOT_DIR/skill/SKILL.md" "$SKILL_DIR/SKILL.md"
cp "$ROOT_DIR/cli/today_left_cli.py" "$SCRIPTS_DIR/today_left_cli.py"
rm -rf "$SCRIPTS_DIR/core"
cp -R "$ROOT_DIR/core" "$SCRIPTS_DIR/core"
find "$SCRIPTS_DIR/core" -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true
chmod +x "$SCRIPTS_DIR/today_left_cli.py"

for agent_dir in "$HOME/.gemini/config/skills" "$HOME/.codex/skills" "$HOME/.claude/skills"; do
  if [ -d "$agent_dir" ]; then
    ln -sfn "$SKILL_DIR" "$agent_dir/today-left"
    echo "  Linked: $agent_dir/today-left"
  fi
done

echo "[2/4] Initializing local config (~/.today-left/config.json) ..."
python3 "$SCRIPTS_DIR/today_left_cli.py" config show >/dev/null

if [[ "$(uname -s)" == "Darwin" ]]; then
  echo "[3/4] Building and installing TodayLeftPet.app ..."
  bash "$ROOT_DIR/macos/build_app.sh"

  echo "[4/4] Installing macOS launchd agents (pet autostart + 11:30/17:30 reminders) ..."
  mkdir -p "$HOME/Library/LaunchAgents" "$HOME/.today-left"
  cat > "$HOME/Library/LaunchAgents/com.todayleft.pet.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.todayleft.pet</string>
    <key>ProgramArguments</key>
    <array>
        <string>${HOME}/Applications/TodayLeftPet.app/Contents/MacOS/TodayLeftPet</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <false/>
    <key>StandardOutPath</key>
    <string>${HOME}/.today-left/pet.log</string>
    <key>StandardErrorPath</key>
    <string>${HOME}/.today-left/pet.log</string>
</dict>
</plist>
EOF

  python3 "$SCRIPTS_DIR/today_left_cli.py" set-schedule --times 11:30 17:30 --launchd 1 >/dev/null

  UID_NUM="$(id -u)"
  if launchctl print "gui/$UID_NUM/com.todayleft.pet" >/dev/null 2>&1; then
    launchctl bootout "gui/$UID_NUM/com.todayleft.pet" 2>/dev/null || true
    sleep 0.6
  fi
  launchctl bootstrap "gui/$UID_NUM" "$HOME/Library/LaunchAgents/com.todayleft.pet.plist" || launchctl kickstart -k "gui/$UID_NUM/com.todayleft.pet"
  echo "Done! TodayLeftPet is running (⌘⇧L: board, ⌘⇧P: show/hide pet)."
else
  echo "Non-macOS detected: installed cross-agent Skill & CLI only."
fi
