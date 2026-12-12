#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p .build/module-cache .build/pm-cache .build/pm-config .build/pm-security
source scripts/swift-sdk.sh
export SWIFTPM_MODULECACHE_OVERRIDE="$CLANG_MODULE_CACHE_PATH"
operation="${1:-build}"
if [ "$#" -gt 0 ]; then shift; fi
extra_args=()
# Swift 6.4+ 默认 swiftbuild 在仅安装 CommandLineTools 时探测 actool 会失败，且检查脚本依赖 .build/debug/*.build 目录结构。
if [[ "$operation" == "build" || "$operation" == "run" || "$operation" == "test" ]]; then
    has_build_system=0
    for arg in "$@"; do
        if [[ "$arg" == "--build-system" || "$arg" == --build-system=* ]]; then
            has_build_system=1
            break
        fi
    done
    if [ "$has_build_system" -eq 0 ] && swift "$operation" --help 2>/dev/null | grep -q -- '--build-system'; then
        extra_args+=(--build-system native)
    fi
fi
exec swift "$operation" "${extra_args[@]}" --disable-sandbox --cache-path "$PWD/.build/pm-cache" --config-path "$PWD/.build/pm-config" --security-path "$PWD/.build/pm-security" -Xswiftc -module-cache-path -Xswiftc "$CLANG_MODULE_CACHE_PATH" "$@"
