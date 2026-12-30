#!/usr/bin/env bash
# Runs inside MSYS2 (UCRT64). Installs what UxPlay needs, then builds it.
set -euo pipefail
P=mingw-w64-ucrt-x86_64
packages=(
  $P-gcc $P-cmake $P-ninja $P-pkgconf $P-openssl $P-libplist
  $P-gstreamer $P-gst-plugins-base $P-gst-plugins-good $P-gst-plugins-bad $P-gst-libav
  $P-python
)
# A download mirror can stall for a moment, and pacman then cancels everything.
# Finished downloads are kept, so trying again carries on from there.
for try in 1 2 3 4 5; do
  if pacman -S --needed --noconfirm --disable-download-timeout "${packages[@]}"; then break; fi
  if [ "$try" = 5 ]; then echo "Downloads failed 5 times. Check your internet connection."; exit 1; fi
  echo "Download problem. Trying again ($try of 4)..."
  sleep 5
done
src=/usr/src/phonestage/airplay-receiver
cmake -S "$src" -B "$src/build" -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build "$src/build"
install -m755 "$src/build/uxplay.exe" /ucrt64/bin/uxplay.exe
/ucrt64/bin/uxplay.exe -v
/ucrt64/bin/python -c "import ctypes, http.server"
echo "Build finished."
