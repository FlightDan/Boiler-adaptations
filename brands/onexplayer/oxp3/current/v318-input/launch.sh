#!/bin/bash
set -eu
base=/var/lib/boiler-oxp3-v318-input
stock=/usr/bin/inputplumber
gyro=/var/lib/oxp3-gyro-v1/inputplumber
old=/var/lib/oxp3-gyro-v1/launch.sh
conf=/etc/systemd/system/inputplumber.service.d/oxp3-gyro-v1.conf
stock_hash=246c9df39be0d375f4fb80a4ab0c737672d2ed26f872c9d3486e8b129feefdd1
gyro_hash=1107d95c34863c7865cac64183673135098d77265a32763c22fc7efbc1893aa3
hash() { sha256sum "$1" | cut -d ' ' -f 1; }
fallback() {
  if [ -f "$conf" ] && grep -Fqx 'ExecStart=/var/lib/oxp3-gyro-v1/launch.sh' "$conf" && [ -x "$old" ]; then exec "$old" "$@"; fi
  exec "$stock" "$@"
}
[ -x "$stock" ] || exit 1
[ "$(hash "$stock")" = "$stock_hash" ] || fallback "$@"
[ "$("$stock" --version)" = 'inputplumber 0.78.0' ] || fallback "$@"
if [ -f "$conf" ]; then
  [ "$(hash "$conf")" = 7f63d87e14553a7c274d99eb58d4ae292e56bc8a873f7b29a56d5ed3e0b1506e ] || fallback "$@"
  [ -x "$old" ] && [ "$(hash "$old")" = 57d5822fd1bc56c6dbba01d9775a30cffeb3ab3f47bfbfc778478edcba5bce95 ] || fallback "$@"
  if [ -d /sys/module/oxp3_bmi260 ] && [ -x "$gyro" ] && "$gyro" --version >/dev/null 2>&1; then
    [ "$(hash "$gyro")" = "$gyro_hash" ] || fallback "$@"
    candidate=inputplumber-gyro
  else
    candidate=inputplumber-stock
  fi
else
  candidate=inputplumber-stock
fi
expected=$(awk -v file="$candidate" '$2 == file {print $1}' "$base/SHA256SUMS")
[ -n "$expected" ] && [ "$(hash "$base/$candidate")" = "$expected" ] || fallback "$@"
"$base/$candidate" --version >/dev/null 2>&1 || fallback "$@"
exec "$base/$candidate" "$@"
