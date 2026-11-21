# Lepulse Lescale F4 for Home Assistant

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/)

Local Bluetooth integration for the **Lepulse Lescale F4** body scale (ICOMON
model FI2016LB, Fitdays app family). No cloud, works with local adapters and
ESPHome Bluetooth proxies.

*Deutsch weiter unten.*

## English

### Features

* Automatic discovery (service `FFB0` + manufacturer id `0x28AC`)
* Persons as sub-entries (name, height, year of birth, sex, approximate weight)
* Every weigh-in is assigned automatically to the person with the closest
  reference weight (last assigned weigh-in, or the approximate weight from the
  profile for the first one). Tolerance (default ±8 kg) is a safety net only;
  outside of it the weigh-in goes to *Last unassigned measurement*. Weigh-ins
  below 20 kg (objects, pets) are ignored.
* Per person: weight, impedance, pulse, BMI, body fat, fat-free mass, body
  water, skeletal muscle mass, bone mass, basal metabolic rate, time of last
  measurement. Values survive restarts. If a weigh-in has no impedance (stepped
  off too early), the body values of the last weigh-in with impedance are kept
  (attribute `body_measured_at`).
* Weigh-ins stored in the scale while HA was not connected are imported if they
  are newer than the last known measurement.

**Body composition is an approximation.** It uses published BIA equations
(Sun et al. 2003, Janssen et al. 2000, Katch-McArdle; bone mass as 5 % of
fat-free mass) that were developed for hand-to-foot measurement. The F4
measures foot-to-foot. Values will differ from the Fitdays app and are not
medical data.

### Installation

* Manual: copy `custom_components/lepulse_scale` into your HA `config/custom_components/`
  folder and restart Home Assistant.
* HACS (later): add this repository as a custom repository (category
  *Integration*).

Then: *Settings → Devices & services*, confirm the discovered scale and add
one person per user (*Add person*).

### Options

* **Matching tolerance** (default 8 kg)
* **Send user data to the scale** (default on): sends clock + profiles like the
  vendor app (frames `B1`/`B2`, partly reverse engineered, see
  [docs/PROTOCOL.md](docs/PROTOCOL.md)). Probably needed for impedance and pulse.

### Connection strategy

The scale keeps advertising even when idle, so the integration does not
connect on every advertisement:

1. **Wake-up:** an advertisement after ≥ 30 s of silence connects immediately
   (at most once every 10 s).
2. **Probe:** while the scale is visible, it connects every 30 s. After a
   connection with nobody on the scale the interval doubles up to 10 min. It
   resets to 30 s once weight was seen.
3. **Cooldown:** 120 s after a completed weigh-in.
4. **Session:** subscribe, acknowledge every frame, send user data. The session
   ends 3 s after the result, after 20 s without weight, or after 90 s at most.

Weigh-ins that happen during a backoff are not lost: the scale stores them and
replays them on the next connection.

### Credits

Protocol facts were found with an HCI capture of the vendor app and compared
with the public descriptions of related ICOMON scales in
[openScale](https://github.com/oliexdev/openScale) (`RunstarR6Handler.kt`) and
[ble-scale-sync](https://github.com/KristianP26/ble-scale-sync) (`robi-s9.ts`).
Both are GPL-3.0; no code was taken from them. This project is MIT licensed.

## Deutsch

### Funktionen

* Automatische Erkennung per Bluetooth (auch über ESPHome-Proxys)
* Personen als Unter-Einträge: Name, Größe, Geburtsjahr, Geschlecht,
  ungefähres Gewicht
* Jede Messung wird ohne Rückfrage der Person mit dem kleinsten Abstand zur
  Referenz zugeordnet. Referenz ist die letzte zugeordnete Messung, bei der
  allerersten das ungefähre Gewicht aus dem Profil. So folgt die Zuordnung auch
  langsamen Gewichtsänderungen. Die Toleranz (Standard ±8 kg) ist nur ein
  Sicherheitsnetz; außerhalb landet die Messung in *Letzte nicht zugeordnete
  Messung*. Messungen unter 20 kg (Gegenstände, Tiere) werden ignoriert.
* Pro Person: Gewicht, Impedanz, Puls, BMI, Körperfett, fettfreie Masse,
  Körperwasser, Skelettmuskelmasse, Knochenmasse, Grundumsatz, Zeitpunkt der
  letzten Messung. Die Werte überstehen Neustarts. Hat eine Messung keine
  Impedanz (zu früh abgestiegen), bleiben die Körperwerte der letzten Messung
  mit Impedanz stehen (Attribut `body_measured_at`).
* In der Waage gespeicherte Altmessungen werden übernommen, wenn sie neuer als
  die letzte bekannte sind.

**Körperwerte sind Näherungen.** Sie beruhen auf veröffentlichten
BIA-Formeln für Hand-Fuß-Messung, die Waage misst Fuß-Fuß. Die Werte weichen
von der Fitdays-App ab und sind keine medizinischen Daten.

### Installation

* Von Hand: `custom_components/lepulse_scale` nach `config/custom_components/`
  kopieren und Home Assistant neu starten.
* HACS (später): Repository als benutzerdefiniertes Repository hinzufügen
  (Kategorie *Integration*).

Danach unter *Einstellungen → Geräte & Dienste* die gefundene Waage bestätigen
und für jeden Nutzer *Person hinzufügen*.

### Verbindungsstrategie

Die Waage sendet auch im Ruhezustand. Darum verbindet die Integration nicht
bei jedem Signal: sofort nach ≥ 30 s Funkstille (Aufwachen), sonst alle 30 s,
nach leeren Verbindungen mit wachsender Pause bis 10 min, und 120 s Pause nach
einer fertigen Messung. Messungen in einer Pause gehen nicht verloren, die Waage
liefert sie bei der nächsten Verbindung nach.
