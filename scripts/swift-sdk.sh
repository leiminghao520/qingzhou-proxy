# 由 SwiftPM 入口和独立检查的父进程共同加载，保证 swiftc 使用相同的 SDK。
swift_clt_root=/Library/Developer/CommandLineTools
swift_clt_sdk="$swift_clt_root/SDKs/MacOSX26.5.sdk"
swift_developer_dir="${DEVELOPER_DIR:-$(xcode-select -p 2>/dev/null || true)}"
if [[ "${swift_developer_dir%/}" == "$swift_clt_root" && -z "${SDKROOT:-}" && -d "$swift_clt_sdk" ]]; then
  export SDKROOT="$swift_clt_sdk"
fi
