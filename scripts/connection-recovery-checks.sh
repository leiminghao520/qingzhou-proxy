#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/swift-sdk.sh
mkdir -p .build
bash scripts/swift-local.sh build --product Qingzhou > .build/recovery-build.log 2>&1
objects=(.build/debug/QingzhouKit.build/*.o .build/debug/CQingzhouRoute.build/*.o .build/debug/Yams.build/*.o .build/debug/CYaml.build/src/*.o)
swiftc -parse-as-library -swift-version 5 -I .build/debug/Modules -I Vendor/Yams/Sources/CYaml/include -Xcc -fmodule-map-file=.build/debug/CQingzhouRoute.build/module.modulemap -module-cache-path "$CLANG_MODULE_CACHE_PATH" scripts/connection-recovery-checks.swift "${objects[@]}" -o .build/connection-recovery-checks
.build/connection-recovery-checks
