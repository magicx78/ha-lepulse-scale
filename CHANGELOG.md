# Changelog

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
