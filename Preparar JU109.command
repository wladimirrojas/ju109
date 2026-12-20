#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ "$(uname -s)/$(uname -m)" != Darwin/arm64 ]]; then
  echo "Este paquete requiere un Mac Apple Silicon y Terminal en modo nativo."
  exit 1
fi
export PATH="/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"
if ! command -v brew >/dev/null; then
  echo "Instala Homebrew desde https://brew.sh y vuelve a abrir este archivo."
  exit 1
fi
app="$PWD/JU109 Studio.app"
support="$HOME/Library/Application Support/JU109 Studio"
mkdir -p "$support"
brew install python@3.12 python-tk@3.12 sigrok-cli fluidsynth portaudio cmake pkgconf libsndfile
python="$(brew --prefix python@3.12)/bin/python3.12"
bancos="${1:-$PWD/Bibliotecas}"
if [[ ! -d "$bancos" ]]; then
  bancos="$(osascript -e 'POSIX path of (choose folder with prompt "Selecciona la carpeta de bibliotecas descargada de Drive")')"
fi
"$python" instalar_bibliotecas.py "$bancos"

"$python" -m venv "$support/venv"
"$support/venv/bin/python" -m pip install --disable-pip-version-check numpy sounddevice python-rtmidi pedalboard
prefix="$support/sfizz-1.2.3"
if [[ ! -f "$prefix/lib/libsfizz.dylib" ]]; then
  builddir="$(mktemp -d)"
  git clone --branch 1.2.3 --depth 1 --recurse-submodules --shallow-submodules https://github.com/sfztools/sfizz.git "$builddir/src"
  cmake -S "$builddir/src" -B "$builddir/build" -DCMAKE_BUILD_TYPE=Release -DCMAKE_OSX_ARCHITECTURES=arm64 -DCMAKE_INSTALL_PREFIX="$prefix" -DCMAKE_INSTALL_LIBDIR=lib -DCMAKE_POLICY_VERSION_MINIMUM=3.5 -DSFIZZ_SHARED=ON -DSFIZZ_RENDER=OFF -DSFIZZ_JACK=OFF -DENABLE_LTO=OFF -DSFIZZ_USE_SNDFILE=ON
  cmake --build "$builddir/build" --parallel 4
  cmake --install "$builddir/build"
fi
export JU109_SFIZZ="$prefix/lib/libsfizz.dylib"
export JU109_FLUID="$(brew --prefix fluid-synth 2>/dev/null || brew --prefix fluidsynth)/lib/libfluidsynth.dylib"
"$support/venv/bin/python" -c 'import ctypes,os,tkinter,sounddevice,rtmidi,pedalboard,numpy; [ctypes.CDLL(os.environ[key]) for key in ("JU109_SFIZZ","JU109_FLUID")]'
chmod +x "$app/Contents/MacOS/JU109"
open "$app"
