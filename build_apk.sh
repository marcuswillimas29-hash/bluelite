#!/usr/bin/env bash
set -e

SDK_ROOT="$HOME/.buildozer/android/platform/android-sdk"
BT_DIR="$SDK_ROOT/build-tools/37.0.0"
ANDROID_JAR="${ANDROID_JAR:-$SDK_ROOT/platforms/android-33/android.jar}"
OUT_APK="$HOME/blue-lite/static/downloads/blue-lite.apk"
SRC_DIR="$HOME/blue-lite/android_app/app/src/main"
KS="$HOME/blue-lite/android_app/debug.keystore"
ZIPALIGN="$BT_DIR/zipalign"

mkdir -p "$(dirname "$OUT_APK")"
WORKDIR="$(mktemp -d)"
trap 'rm -rf "$WORKDIR"' EXIT

mkdir -p "$WORKDIR/res/values" "$WORKDIR/gen" "$WORKDIR/obj" "$WORKDIR/dex" "$WORKDIR/apk_work"

if [ -d "$SRC_DIR/res" ]; then
  cp -r "$SRC_DIR/res/." "$WORKDIR/res/"
fi

cat <<'RESEOF' > "$WORKDIR/res/values/styles.xml"
<?xml version="1.0" encoding="utf-8"?>
<resources>
    <style name="AppTheme" parent="@android:style/Theme.DeviceDefault.Light.NoActionBar" />
</resources>
RESEOF

sed 's/@android:style\/Theme\.DeviceDefault\.Light\.NoActionBar/@style\/AppTheme/g' \
  "$SRC_DIR/AndroidManifest.xml" > "$WORKDIR/AndroidManifest.xml"

"$BT_DIR/aapt2" compile --dir "$WORKDIR/res" -o "$WORKDIR/compiled_res.zip"
"$BT_DIR/aapt2" link -o "$WORKDIR/base.apk" \
  -I "$ANDROID_JAR" \
  --manifest "$WORKDIR/AndroidManifest.xml" \
  --min-sdk-version 24 \
  --target-sdk-version 33 \
  --version-code 1 \
  --version-name "1.0" \
  --no-compress \
  --java "$WORKDIR/gen" \
  "$WORKDIR/compiled_res.zip"

javac --release 17 -cp "$ANDROID_JAR" -d "$WORKDIR/obj" \
  "$SRC_DIR/java/com/bluelite/app/MainActivity.java" \
  $(find "$WORKDIR/gen" -name "*.java")

"$BT_DIR/d8" --min-api 24 --lib "$ANDROID_JAR" --output "$WORKDIR/dex" $(find "$WORKDIR/obj" -name "*.class")

unzip -q "$WORKDIR/base.apk" -d "$WORKDIR/apk_work"
cp "$WORKDIR/dex/classes.dex" "$WORKDIR/apk_work/classes.dex"

(
  cd "$WORKDIR/apk_work"
  zip -qr0 "$WORKDIR/unaligned.apk" resources.arsc AndroidManifest.xml 2>/dev/null || true
  zip -qr "$WORKDIR/unaligned.apk" . -x "resources.arsc" "AndroidManifest.xml"
)

"$ZIPALIGN" -p -f 4 "$WORKDIR/unaligned.apk" "$WORKDIR/aligned.apk"

if [ ! -f "$KS" ]; then
  keytool -genkeypair -v -keystore "$KS" -storepass android -keypass android \
    -alias bluelite -keyalg RSA -keysize 2048 -validity 10000 \
    -dname "CN=BlueLite, OU=Dev, O=BlueLite, L=Monrovia, S=Montserrado, C=LR" >/dev/null 2>&1
fi

"$BT_DIR/apksigner" sign --ks "$KS" --ks-key-alias bluelite \
  --ks-pass pass:android --key-pass pass:android \
  --v1-signing-enabled true --v2-signing-enabled true --v3-signing-enabled true \
  --out "$OUT_APK" "$WORKDIR/aligned.apk"

"$BT_DIR/apksigner" verify "$OUT_APK"
ls -lh "$OUT_APK"
