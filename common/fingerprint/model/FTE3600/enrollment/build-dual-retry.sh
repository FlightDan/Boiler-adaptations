#!/usr/bin/bash
set -eu
work=$1
exec podman run --rm --network=none \
  --volume "$work/dual-source-retry:/source:ro" --volume "$work/dual-build-retry:/build:rw" \
  --volume "$work/opencv-4.6.0-7-x86_64.pkg.tar.zst:/inputs/opencv.pkg.tar.zst:ro" \
  --volume "$work/build-dual-inner.sh:/inputs/build.sh:ro" \
  --volume /var/lib/oxp3-installer/fingerprint/lib:/runtime-libs:ro \
  localhost/boiler/ft9365-dual-build:20260716 /bin/bash /inputs/build.sh
