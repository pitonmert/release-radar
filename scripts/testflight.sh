#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
project=ios/ReleaseRadar.xcodeproj
build=${1:-$(awk -F'"' '/"CURRENT_PROJECT_VERSION":/ {print $4; exit}' "$project/project.xcproj")}
[[ "$build" =~ ^[1-9][0-9]*$ ]] || exit 2
root="$HOME/Library/Developer/Xcode/Archives/$(date +%F)"
archive="$root/ReleaseRadar-B$build.xcarchive"
mkdir -p "$root"
if [[ ! -d "$archive" ]]; then
    xcodebuild -project "$project" -scheme ReleaseRadar -configuration Release \
        -destination 'generic/platform=iOS' -archivePath "$archive" \
        -allowProvisioningUpdates CURRENT_PROJECT_VERSION="$build" archive
fi
info="$archive/Info.plist"
[[ $(plutil -extract ApplicationProperties.CFBundleIdentifier raw "$info") == com.pitonmert.releaseradar ]]
[[ $(plutil -extract ApplicationProperties.CFBundleVersion raw "$info") == "$build" ]]
[[ $(plutil -extract ApplicationProperties.Team raw "$info") == QQTRYBXLSV ]]
xcodebuild -exportArchive -archivePath "$archive" -exportOptionsPlist ios/TestFlight.plist \
    -allowProvisioningUpdates
