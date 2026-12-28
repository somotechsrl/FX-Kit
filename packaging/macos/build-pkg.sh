#!/bin/bash
# Completes the package on the Mac: FX-Kit.app with the engine and the audio
# programs, signed ad hoc, in one installer.
# Usage: build-pkg.sh <build-audio output> <engine> <stage.py output> <destination>
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
audio=$(cd "$1" && pwd)/local
engine=$2 payload=$3
mkdir -p "$4"; destination=$(cd "$4" && pwd)
version=$(cat "$payload/VERSION")
export MACOSX_DEPLOYMENT_TARGET=11.0
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
app="$work/root/FX-Kit.app"; kit="$app/Contents/Resources/fx-kit"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
cp -R "$payload" "$kit"
mkdir -p "$kit/bin" "$kit/lib/jack" "$kit/carla"
install -m 755 "$engine" "$kit/bin/fx-kit-engine"
install -m 755 "$audio/bin/jackd" "$audio/bin/sooperlooper" "$kit/bin/"
install -m 755 "$audio"/lib/jack/jack_{coreaudio,dummy}.so "$kit/lib/jack/"
install -m 755 "$audio/lib/libcarla_standalone2.dylib" "$kit/carla/"
strip -S -x "$kit"/bin/* "$kit"/carla/* 2>/dev/null

# Copies a library of this build, and those it needs, beside the programs and
# makes every reference relative to the file that has it.
relocate() {
    local file=$1 prefix=$2 dependency name
    while read -r dependency; do
        [[ $dependency == "$audio"/* ]] || continue
        name=$(basename "$dependency")
        if [ ! -e "$kit/lib/$name" ]; then
            install -m 755 "$dependency" "$kit/lib/$name"
            install_name_tool -id "@loader_path/$name" "$kit/lib/$name"
            relocate "$kit/lib/$name" "@loader_path"
        fi
        install_name_tool -change "$dependency" "$prefix/$name" "$file"
    done < <(otool -L "$file" | awk 'NR>1{print $1}')
}
for file in "$kit"/bin/*; do relocate "$file" "@loader_path/../lib"; done
for file in "$kit"/lib/jack/*.so; do
    install_name_tool -id "@loader_path/$(basename "$file")" "$file"
    relocate "$file" "@loader_path/.."
done
for file in "$kit"/carla/*; do
    install_name_tool -id "@loader_path/$(basename "$file")" "$file"
    relocate "$file" "@loader_path/../lib"
done
# Loaded by name by the engine.
for name in libjack.0.dylib libsndfile.1.dylib libsamplerate.0.dylib; do
    [ -e "$kit/lib/$name" ] && continue
    install -m 755 "$audio/lib/$name" "$kit/lib/$name"
    install_name_tool -id "@loader_path/$name" "$kit/lib/$name"
    relocate "$kit/lib/$name" "@loader_path"
done
ln -s libjack.0.dylib "$kit/lib/libjack.dylib" # The name Carla opens.
if otool -L "$kit"/bin/* "$kit"/carla/* "$kit"/lib/*.dylib "$kit"/lib/jack/*.so | grep -E '^\s+/' | grep -vE '^\s+/(usr/lib|System)/'; then
    echo "Librerie esterne al pacchetto" >&2; exit 1
fi

clang -O2 -fobjc-arc -arch x86_64 -framework Cocoa -framework AVFoundation \
    "$here/main.m" -o "$app/Contents/MacOS/FX-Kit"
icons="$work/FX-Kit.iconset"; mkdir "$icons"
for size in 16 32 128 256; do
    sips -z $size $size "$payload/runtime/fx-kit.png" --out "$icons/icon_${size}x$size.png" >/dev/null
done
iconutil -c icns "$icons" -o "$app/Contents/Resources/FX-Kit.icns"
cat > "$app/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>net.studiorizzi.fx-kit</string>
<key>CFBundleName</key><string>FX-Kit</string>
<key>CFBundleExecutable</key><string>FX-Kit</string>
<key>CFBundleIconFile</key><string>FX-Kit</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>$version</string>
<key>CFBundleVersion</key><string>$version</string>
<key>CFBundleDevelopmentRegion</key><string>it</string>
<key>CFBundleLocalizations</key><array><string>it</string><string>en</string></array>
<key>LSMinimumSystemVersion</key><string>11.0</string>
<key>LSApplicationCategoryType</key><string>public.app-category.music</string>
<key>NSHighResolutionCapable</key><true/>
<key>NSHumanReadableCopyright</key><string>Guido Rizzi, GPL-3.0-or-later</string>
<key>NSMicrophoneUsageDescription</key><string>FX-Kit registra i loop e applica gli effetti agli ingressi audio. / FX-Kit records loops and processes the audio inputs.</string>
</dict></plist>
PLIST
plutil -lint "$app/Contents/Info.plist" >/dev/null
chmod -R u+w,go-w,a+rX "$app"; xattr -cr "$app"
for file in "$kit"/lib/*.dylib "$kit"/lib/jack/*.so "$kit"/carla/* "$kit"/bin/*; do codesign --force -s - "$file" 2>/dev/null; done
codesign --force -s - "$app"
codesign --verify --deep --strict "$app"

# Always /Applications, even when another copy of the application exists.
pkgbuild --analyze --root "$work/root" "$work/components.plist" >/dev/null
plutil -replace 0.BundleIsRelocatable -bool false "$work/components.plist"
pkgbuild --root "$work/root" --component-plist "$work/components.plist" --identifier net.studiorizzi.fx-kit \
    --version "$version" --install-location /Applications "$work/FX-Kit.pkg" >/dev/null
cat > "$work/distribution.xml" <<XML
<?xml version="1.0" encoding="utf-8"?>
<installer-gui-script minSpecVersion="2">
<title>FX-Kit $version</title>
<options customize="never" require-scripts="false" hostArchitectures="x86_64"/>
<volume-check><allowed-os-versions><os-version min="11.0"/></allowed-os-versions></volume-check>
<license file="LICENSE.txt"/>
<choices-outline><line choice="fx-kit"/></choices-outline>
<choice id="fx-kit" title="FX-Kit"><pkg-ref id="net.studiorizzi.fx-kit"/></choice>
<pkg-ref id="net.studiorizzi.fx-kit" version="$version" onConclusion="none">FX-Kit.pkg</pkg-ref>
</installer-gui-script>
XML
mkdir "$work/texts"; cp "$payload/licenses/FX-Kit-LICENSE.txt" "$work/texts/LICENSE.txt"
name="fx-kit-bundle_${version}_macos-x86_64.pkg"
productbuild --distribution "$work/distribution.xml" --resources "$work/texts" \
    --package-path "$work" "$destination/$name" >/dev/null
(cd "$destination" && shasum -a 256 "$name" | tee "$name.sha256")
