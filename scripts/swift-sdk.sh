# 由 SwiftPM 入口和独立检查的父进程共同加载，保证 swiftc 使用相同的 SDK。
# 独立编译也复用项目缓存，保留调用方指定的缓存目录。
if [[ -z "${CLANG_MODULE_CACHE_PATH:-}" ]]; then
  swift_cache_dir="$(dirname "${BASH_SOURCE[0]}")/../.build/module-cache"
  mkdir -p "$swift_cache_dir"
  export CLANG_MODULE_CACHE_PATH="$(cd "$swift_cache_dir" && pwd -P)"
fi
swift_clt_root=/Library/Developer/CommandLineTools
swift_clt_sdk="$swift_clt_root/SDKs/MacOSX26.5.sdk"
swift_developer_dir="${DEVELOPER_DIR:-$(xcode-select -p 2>/dev/null || true)}"
if [[ "${swift_developer_dir%/}" == "$swift_clt_root" && -z "${SDKROOT:-}" && -d "$swift_clt_sdk" ]]; then
  export SDKROOT="$swift_clt_sdk"
fi

# Python 检查通过 bash 直接执行本文件，保留调用方的工作目录和参数。
if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  exec swiftc "$@"
fi
