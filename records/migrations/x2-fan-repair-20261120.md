# X2 Mini fan and battery repair — 2026-11-20

The X2 model TOON references the external fan module lock, its upstream DMI patch and GPL license. The retained module uses the pre-existing oxpec source and lock-release changes, patched for ONE-NETBOOK / ONEXPLAYER X2Mini, and is built for the locked 7.2.4 Valve kernel. The retained build input inventory is pinned in the lock; equivalence to the official Valve source is not established. The build reports BTF modules disabled and a pahole mismatch.

The repair builder reads a pinned local-test base and the exact external modules, injects the X2 fan module into both existing installation targets from a single payload member, adds the model fan telemetry fallback and guarded battery backend, and carries the FTE3600 runtime and license evidence. Existing installation, maintenance and recovery transactions remain responsible for target changes.

Source and package validation are separate from actual installation, maintenance upgrade and recovery, first-boot testing and physical X2 fan, charging and fingerprint acceptance. Those hardware and lifecycle gates remain pending. This is an unsigned local test and is not a release.
