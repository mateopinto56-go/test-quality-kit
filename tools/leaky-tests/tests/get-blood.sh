#!/usr/bin/env bash
# Downloads Blood 0.0.26 for Linux x86-64 into FOLDER and checks it against the known SHA-256.
#   get-blood.sh FOLDER
set -eu
mkdir -p "$1"; cd "$1"
curl -fsSL -o blood.tar.gz https://github.com/anomalyco/blood/releases/download/v0.0.26/blood-0.0.26-linux-x86_64.tar.gz
echo "48d8559540831112ae35d5699db990eec5176566eee8e3ac29505fd34e62c1e6  blood.tar.gz" | sha256sum -c -
tar -xzf blood.tar.gz
