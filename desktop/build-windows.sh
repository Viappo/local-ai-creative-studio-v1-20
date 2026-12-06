#!/usr/bin/env bash
# Compila l'app desktop (bin/LACS.exe) e il Process Supervisor (bin/StudioLauncher.exe) per Windows x64.
#
# Su Windows: `cargo build --release -p lacs-desktop` (Rust MSVC) e `go build` nella cartella launcher.
# Da Linux (come per le release): toolchain Rust con i sorgenti della libreria standard, mingw-w64 e Go.
#   apt install gcc-mingw-w64-x86-64 g++-mingw-w64-x86-64
#   (sorgenti della std in $(rustc --print sysroot)/lib/rustlib/src/rust/library)
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
root="$(dirname "$here")"
cd "$here"
RUSTC_BOOTSTRAP=1 cargo build --release -p lacs-desktop --target x86_64-pc-windows-gnu -Zbuild-std=std,panic_abort
cp target/x86_64-pc-windows-gnu/release/LACS.exe "$root/bin/LACS.exe"
loader="$(find "${CARGO_HOME:-$HOME/.cargo}/registry/src" -path "*webview2-com-sys-*/x64/WebView2Loader.dll" | sort | tail -1)"
cp "$loader" "$root/bin/WebView2Loader.dll"
cd "$root/launcher"
GOOS=windows GOARCH=amd64 CGO_ENABLED=0 go build -trimpath -ldflags "-s -w" -o "$root/bin/StudioLauncher.exe" .
cd "$root/bin" && sha256sum LACS.exe StudioLauncher.exe WebView2Loader.dll
