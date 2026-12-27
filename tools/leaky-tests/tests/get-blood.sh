#!/usr/bin/env bash
# Downloads Blood 0.0.24 for Linux x86-64 into FOLDER and checks it against the known SHA-256.
#   get-blood.sh FOLDER
set -eu
mkdir -p "$1"; cd "$1"
curl -fsSL -o blood.tar.gz https://github.com/anomalyco/blood/releases/download/v0.0.24/blood-0.0.24-linux-x86_64.tar.gz
echo "e17a873659d8efbc8b772a50fdfda5d4caa34918f03d69b7bbc519028aceda94  blood.tar.gz" | sha256sum -c -
tar -xzf blood.tar.gz
