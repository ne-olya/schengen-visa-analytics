#!/bin/sh
set -eu

demo_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
app_dir="$demo_dir/build/Vizavi.app"
mkdir -p "$app_dir/Contents/MacOS" "$app_dir/Contents/Resources" "$demo_dir/build/module-cache"
cp "$demo_dir/vizavi-france-demo.html" "$app_dir/Contents/Resources/"
cat > "$app_dir/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleExecutable</key><string>Vizavi</string>
  <key>CFBundleIdentifier</key><string>ru.itmo.vizavi.france</string>
  <key>CFBundleName</key><string>Визави</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>LSMinimumSystemVersion</key><string>14.0</string>
  <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
PLIST
swiftc -module-cache-path "$demo_dir/build/module-cache" "$demo_dir/Vizavi.swift" -o "$app_dir/Contents/MacOS/Vizavi"
printf '%s\n' "$app_dir"
