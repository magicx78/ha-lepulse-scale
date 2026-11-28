# Changelog

## 0.1.3 - 2026-11-28

### Changed

* With several connectable Bluetooth proxies or adapters in range, the number
  of connect attempts grows with them (4 for one, 6 for two, 8 for three or
  more), so Home Assistant gives each proxy a turn before the session fails.
  Proxies with all connection slots taken are not counted.
* The whole connect phase is capped at 180 s.
* The failure warning lists the candidate proxies with signal strength and new
  failed connects (`paths: ...`) instead of "last heard via", which named the
  proxy that last heard the scale, not the one used to connect.

### Added

* Diagnostics: the last session shows `paths`, `attempts_allowed`,
  `failed_paths` and `connected_via`. Failure counts and the connected proxy
  need a Home Assistant with a recent habluetooth; otherwise they stay empty.
* Info message when the connection did not go through the strongest proxy.

## 0.1.2 - 2026-11-28

### Changed

* Connecting tries up to 4 times (was 2), so Home Assistant can fall back to
  another Bluetooth proxy when the nearest one fails to connect.
* Repeated connection failures are now visible: one warning after 3 failed
  sessions in a row (further ones stay at debug), one info message when a
  session works again.

### Added

* Diagnostics show which Bluetooth scanner or proxy last heard the scale
  (`last_source`, `last_scanner`).

## 0.1.1 - 2026-11-21

### Changed

* Body composition sensors keep the values of the last weigh-in with impedance
  when a new weigh-in has none; weight and BMI still update. New attribute
  `body_measured_at` on these sensors shows when the values were measured.

## 0.1.0 - 2026-11-21

### Added

* First version: Bluetooth discovery and config flow for the Lescale F4 (FI2016LB)
* Frame codec (`protocol.py`) with checksum, live weight, result, history
  records, acknowledgements and the vendor-app user frames `B1`/`B2`
* Person profiles as config subentries; automatic assignment by closest
  reference weight (tolerance ±8 kg, weigh-ins under 20 kg ignored)
* Per-person sensors incl. BIA body composition estimates, restored after restart
* Live weight and "last unassigned measurement" sensors on the scale device
* Connection heuristic with wake-up detection, backoff and cooldown
* Redacted diagnostics, English and German translations
* CI: ruff, pytest (Python 3.13 and 3.14), hassfest, HACS validation
