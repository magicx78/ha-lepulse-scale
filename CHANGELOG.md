# Changelog

## 0.1.5 - 2026-12-28

Checked against Home Assistant 2026.12.4 and 2026.2.3.

### Fixed

* A weigh-in is no longer lost when the entry reloads within a second after it
  (for example because a person was edited); pending data is written on unload.
* A result is stored before it is acknowledged. A connection lost during the
  acknowledgement no longer costs the weigh-in.
* If a person's weight moved outside the tolerance, every new weigh-in stayed
  unassigned. Changing the approximate weight in the profile now sets a new
  reference until the next assigned weigh-in.
* The user list sent to the scale starts with the current user, as in the vendor
  app. With more than three persons the current user could be missing.
* The UTC offset sent to the scale follows the time zone of Home Assistant, not
  the one of the process.
* Records from the scale memory with a time in the future are limited to now.
* Outdated cached Bluetooth services are dropped when a characteristic is missing.
* A damaged stored record no longer prevents the setup.
* Editing a person rejects a name another person already has.
* `connected` on the live weight sensor is only true while really connected.

### Privacy

* Removing the integration deletes the stored measurements.
* Diagnostics redact the scale address inside error texts, and the sex.

### Changed

* No extra active Bluetooth scans: the integration only needs the plain
  advertisement, newer Home Assistant versions scheduled active scans for it.
* Repeated identical live values no longer update all entities.
* Sensors have icons.
* Tests use Home Assistant's own `pytest-homeassistant` on Python 3.14 and also
  run weekly, so that breaking changes in a new release show up early.

## 0.1.4 - 2026-11-28

### Changed

* Wake detection by presence: the scale advertises only in bursts of about
  13 s while awake and accepts connections only then, and Home Assistant does
  not forward repeated identical packets. The integration now polls the time
  of the last packet every 2 s (was 15 s) and connects only while the scale
  was heard within the last 15 s. A new burst after at least 30 s of silence
  connects right away, resets the probe interval and overrides the cooldown
  after a weigh-in (after the 10 s minimum spacing).
* The integration no longer connects while the scale is silent. Sessions
  skipped because no connection path exists no longer lengthen the probe
  interval (debug log only).
* A connect that fails right away is retried inside the same burst (after 3 s,
  up to 3 times per wake-up, only while the scale still advertises, also during
  the cooldown). Retries do not double the probe interval again; diagnostics
  `policy.burst_retries_done` shows the count.
* A running connect is not aborted when the scale goes silent; only starting a
  session depends on a fresh packet.

### Added

* Diagnostics `policy`: `last_seen` (age of the last packet in seconds),
  `skipped_sessions`.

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
