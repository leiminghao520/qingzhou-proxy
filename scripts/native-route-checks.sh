#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/swift-sdk.sh
bash scripts/swift-local.sh build --product QingzhouHelper
objects=(.build/debug/QingzhouKit.build/*.o .build/debug/CQingzhouRoute.build/*.o .build/debug/Yams.build/*.o .build/debug/CYaml.build/src/*.o)
swiftc -parse-as-library -swift-version 5 -I .build/debug/Modules -I Vendor/Yams/Sources/CYaml/include \
    -Xcc -fmodule-map-file=.build/debug/CQingzhouRoute.build/module.modulemap -module-cache-path "$CLANG_MODULE_CACHE_PATH" \
    Sources/QingzhouHelper/HelperRecoveryRecords.swift Sources/QingzhouHelper/HelperJournal.swift scripts/native-route-checks.swift scripts/native-route-scenarios.swift "${objects[@]}" -o .build/native-route-checks
.build/native-route-checks "$@"
