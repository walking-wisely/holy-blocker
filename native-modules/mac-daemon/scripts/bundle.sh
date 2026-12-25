#!/bin/bash
# Build holy-blocker-macd and wrap it in a signed HolyBlockerDaemon.app.
#
# The bundle exists for one reason: TCC keys a permission grant to a code-signing identity, and a
# bare SwiftPM executable has only an ad-hoc identity derived from its cdhash — which changes on
# every `swift build`, taking every grant with it.
#
# SwiftPM cannot emit an .app, and an .xcodeproj would put a second, unreviewable source of truth
# next to Package.swift. So the assembly lives in `AppBundle`, under test, and this script is only
# the two steps that must happen outside the binary: build it, then ask it to bundle itself.
#
# Signing identity:
#   HOLY_BLOCKER_SIGNING_IDENTITY unset  -> ad-hoc. Runnable, but grants die on the next build.
#   set to a keychain identity name      -> stable. Required before granting anything for real.
#
# A self-signed certificate from Keychain Access ("Certificate Assistant > Create a Certificate",
# type "Code Signing") is an acceptable development identity. What matters is that it is the *same*
# certificate across rebuilds, not where it came from.
set -euo pipefail

cd "$(dirname "$0")/.."

CONFIGURATION="${CONFIGURATION:-debug}"
IDENTITY="${HOLY_BLOCKER_SIGNING_IDENTITY:--}"
OUTPUT="${OUTPUT:-.build}"

# The daemon links libtext_policy_ffi.dylib, which is generated rather than committed. This has to
# run before `swift build`, and the same staged copy is what gets embedded in the bundle below —
# the bundled dylib must be the one the executable was linked against, not another build of it.
./scripts/build-ffi.sh

# The development kill switch exists only in a binary compiled with HOLY_BLOCKER_DEV_BUILD, built
# into its own scratch path so a release build never reuses its objects.
BUILD_ARGS=(-c "$CONFIGURATION")
if [[ "${HOLY_BLOCKER_BUNDLE_FLAVOR:-release}" == "development" ]]; then
    BUILD_ARGS+=(--scratch-path .build-dev -Xswiftc -DHOLY_BLOCKER_DEV_BUILD)
fi

swift build "${BUILD_ARGS[@]}"

BINARY="$(swift build "${BUILD_ARGS[@]}" --show-bin-path)/holy-blocker-macd"
[[ -x "$BINARY" ]] || { echo "bundle.sh: no binary at $BINARY" >&2; exit 1; }

# The classifier model is sealed inside the bundle with its manifest and notices. MODEL_DIR is
# what `machine-learning/bench/export.py` writes; without it the bundle verb warns and image
# scanning is off.
MODEL_DIR="${MODEL_DIR:-$PWD/../../data/models/freepik-nsfw}"
MODEL="$PWD/.ffi/image-model"
rm -rf "$MODEL"
if [[ -d "$MODEL_DIR/model.mlpackage" ]]; then
    mkdir -p "$MODEL"
    xcrun coremlcompiler compile "$MODEL_DIR/model.mlpackage" "$MODEL"
    mv "$MODEL/model.mlmodelc" "$MODEL/image-model.mlmodelc"
    cp "$MODEL_DIR/model.json" "$MODEL_DIR"/LICENSE-*.txt image-model.json "$MODEL/"
fi

# The signed domain list is sealed the same way. BLOCKLIST_DIR is a `domain-blocklist` output
# directory (current/ and previous/) and BLOCKLIST_KEY_DIR holds <key id>.pub raw public keys; set
# both, unless HOLY_BLOCKER_ALLOW_NO_BLOCKLIST=1 for a development bundle.
if [[ -n "${BLOCKLIST_DIR:-}" || -n "${BLOCKLIST_KEY_DIR:-}" ]]; then
    [[ -n "${BLOCKLIST_DIR:-}" && -n "${BLOCKLIST_KEY_DIR:-}" ]] \
        || { echo "bundle.sh: set both BLOCKLIST_DIR and BLOCKLIST_KEY_DIR" >&2; exit 1; }
    "$BINARY" bundle "$OUTPUT" "$IDENTITY" "$PWD/.ffi/lib" "$MODEL" "$BLOCKLIST_DIR" "$BLOCKLIST_KEY_DIR"
else
    "$BINARY" bundle "$OUTPUT" "$IDENTITY" "$PWD/.ffi/lib" "$MODEL"
fi

echo
APP="HolyBlockerDaemon.app"
[[ "${HOLY_BLOCKER_BUNDLE_FLAVOR:-release}" == "development" ]] && APP="HolyBlockerDaemonDev.app"
echo "next: $OUTPUT/$APP/Contents/MacOS/holy-blocker-macd bundle-status"
