#!/usr/bin/env bash
# The signed OTA must be the owner inbox. Keep the classic client out of this artifact.
set -euo pipefail
apk=$1
build_tools=$2
scratch=$(mktemp -d)
"$build_tools/aapt" dump xmltree "$apk" AndroidManifest.xml > "$scratch/manifest"
for item in 'com.aaron.jarvisvoice.OwnerActivity' 'com.aaron.jarvisvoice.UpdatesActivity' \
    'android.permission.USE_BIOMETRIC' 'android.permission.REQUEST_INSTALL_PACKAGES' \
    'android.intent.category.LAUNCHER' '="/connect"' '="/google"' '="/microsoft"'; do
    grep -Fq "$item" "$scratch/manifest"
done
if grep -Eq 'RECORD_AUDIO|FOREGROUND_SERVICE_MICROPHONE|HomeActivity|VoiceService|AutonomyActivity|SettingsActivity|ImprovementsActivity|WearChannelListenerService' "$scratch/manifest"; then
    echo "Unexpected legacy phone component in owner package" >&2
    exit 1
fi
grep -Eq 'android:usesCleartextTraffic.*0x0$' "$scratch/manifest"
grep -Eq 'android:allowBackup.*0x0$' "$scratch/manifest"
unzip -Z1 "$apk" >"$scratch/paths"
grep -E '^classes[0-9]*\.dex$' "$scratch/paths" > "$scratch/dex"
while read -r part; do
    unzip -p "$apk" "$part" > "$scratch/$part"
    "$build_tools/dexdump" "$scratch/$part" >> "$scratch/classes"
done < "$scratch/dex"
for component in OwnerActivity OwnerCore OwnerVault OwnerPairing UpdatesActivity UpdateManager ApkVerifier ApkInstaller; do
    grep -Fq "Class descriptor  : 'Lcom/aaron/jarvisvoice/$component;'" "$scratch/classes"
done
if grep -Eq 'Lcom/aaron/jarvisvoice/(HomeActivity|HomeClient|HomeDetailActivity|SettingsActivity|DeveloperClient|VoiceService|WearChannelListenerService);' "$scratch/classes"; then
    echo "Owner package contains the old interface" >&2
    exit 1
fi
echo "Owner mode and verified updater present. Legacy interface and microphone absent."
