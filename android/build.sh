#!/bin/bash
# Builds the Android app with the Android SDK's own tools: build.sh <out.apk> <version code> <keystore> <alias> [debug]
# The keystore's password is in KEY_PASSWORD. "debug" lets the tests look inside the page.
set -euo pipefail
out=$(realpath -m "$1") code=$2 store=$(realpath "$3") alias=$4
cd "$(dirname "$0")"
tools=$(ls -d "$ANDROID_HOME"/build-tools/3[5-9]* | grep -v -- -rc | sort -V | tail -1)
jar=$(ls "$ANDROID_HOME"/platforms/android-3[5-9]*/android.jar | sort -V | head -1)
work=$(mktemp -d); mkdir "$work/gen" "$work/classes"
"$tools/aapt2" compile --dir res -o "$work/res.zip"
"$tools/aapt2" link -o "$work/app.apk" -I "$jar" --manifest AndroidManifest.xml --java "$work/gen" --min-sdk-version 26 --target-sdk-version 35 \
  --version-code "$code" --version-name "1.$code" ${5:+--debug-mode} "$work/res.zip"
javac -Xlint:-options -Xlint:-deprecation --release 17 -cp "$jar" -d "$work/classes" $(find src "$work/gen" -name '*.java')
"$tools/d8" --release --min-api 26 --lib "$jar" --output "$work" $(find "$work/classes" -name '*.class')
(cd "$work" && zip -q app.apk classes.dex)
"$tools/zipalign" -f 4 "$work/app.apk" "$work/aligned.apk"
"$tools/apksigner" sign --ks "$store" --ks-key-alias "$alias" --ks-pass env:KEY_PASSWORD --out "$out" "$work/aligned.apk"
"$tools/apksigner" verify --print-certs "$out"
