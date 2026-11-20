#!/usr/bin/bash
set -eu
mkdir -p /opt/opencv46
bsdtar -xf /inputs/opencv.pkg.tar.zst -C /opt/opencv46
sed -i 's|^prefix=/usr$|prefix=/opt/opencv46/usr|' /opt/opencv46/usr/lib/pkgconfig/opencv4.pc
mkdir -p /opt/opencv46/linked
for name in calib3d features2d flann imgproc core; do
  test -f "/runtime-libs/libopencv_${name}.so.406"
  ln -s "/runtime-libs/libopencv_${name}.so.406" "/opt/opencv46/linked/libopencv_${name}.so"
done
sed -i '/^Libs:/c Libs: -L/opt/opencv46/linked -lopencv_calib3d -lopencv_features2d -lopencv_flann -lopencv_imgproc -lopencv_core' /opt/opencv46/usr/lib/pkgconfig/opencv4.pc
export PKG_CONFIG_PATH=/opt/opencv46/usr/lib/pkgconfig
export LDFLAGS=-Wl,-rpath-link=/runtime-libs
export LD_LIBRARY_PATH=/runtime-libs
test "$(pkg-config --modversion opencv4)" = 4.6.0
if ! test -f /build/build.ninja; then
  meson setup /build /source --prefix=/usr --buildtype=release -Ddrivers=bf63112,fte3600 -Dgtk-examples=false -Ddoc=false -Dintrospection=false -Dinstalled-tests=false -Dudev_rules=disabled -Dudev_hwdb=disabled -Dfte3600-firmware-dir=/dev/null/firmware
fi
meson compile -C /build -j4
meson test -C /build --no-rebuild --print-errorlogs --num-processes 2 bf63112-sigfm fte3600-auth fte3600-device-session fte3600-linux-board fte3600-linux-runtime fte3600-fw9369-release fte3600-fw9369-runtime
meson install -C /build --no-rebuild --destdir /build/stage
