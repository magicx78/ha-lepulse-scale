<p align="center">
  <img src="docs/images/readme-banner.svg" alt="Lescale F4 – Deine Waage. Dein Home Assistant." width="100%">
</p>

<p align="center">
  <strong>Deine Bluetooth-Waage – direkt in Home Assistant.</strong><br>
  Eine lokale Community-Integration für die Lepulse Lescale F4, ganz ohne Cloud.
</p>

<p align="center">
  <a href="https://github.com/magicx78/ha-lepulse-scale/releases/latest"><img src="https://img.shields.io/github/v/release/magicx78/ha-lepulse-scale?label=RELEASE&amp;color=aaff00&amp;labelColor=060412" alt="Aktueller Release"></a>
  <a href="https://github.com/magicx78/ha-lepulse-scale"><img src="https://img.shields.io/badge/HACS-CUSTOM-aaff00?labelColor=060412" alt="HACS Custom Repository"></a>
  <a href="https://github.com/magicx78/ha-lepulse-scale/actions/workflows/tests.yaml"><img src="https://img.shields.io/github/actions/workflow/status/magicx78/ha-lepulse-scale/tests.yaml?branch=main&amp;label=TESTS&amp;labelColor=060412&amp;color=00ffaa" alt="Tests"></a>
  <a href="https://github.com/magicx78/ha-lepulse-scale/issues"><img src="https://img.shields.io/badge/COMMUNITY-WELCOME-ff0088?labelColor=060412" alt="Community willkommen"></a>
</p>

<p align="center">
  <a href="#01--auf-einen-blick">Übersicht</a> ·
  <a href="#03--installation">Installation</a> ·
  <a href="#04--projektstand">Projektstand</a> ·
  <a href="#05--mitmachen">Mitmachen</a> ·
  <a href="docs/PROTOCOL.md">Protokoll</a>
</p>

---

> [!IMPORTANT]
> **Wir lernen noch – und freuen uns über Hilfe!** Wir sind Anfänger und entwickeln dieses Projekt mit viel Neugier, Ausprobieren und Unterstützung durch KI: eben **Vibe Coding**. Das Projekt wächst aktiv weiter. Fehler, Verbesserungsideen, Code-Reviews und freundliche Hinweise sind ausdrücklich willkommen.

## `01 /` Auf einen Blick

**Lescale F4** verbindet die Körperwaage **Lepulse Lescale F4** (ICOMON-Modell FI2016LB, App-Familie Fitdays) lokal per **Bluetooth** mit Home Assistant. Es reicht ein Bluetooth-Adapter am Home-Assistant-Rechner oder ein **ESPHome-Bluetooth-Proxy** in Reichweite der Waage. Eine Cloud oder ein Hersteller-Konto braucht es nicht.

| | Was dich erwartet |
| :--- | :--- |
| 📡 **Automatische Erkennung** | Home Assistant findet die Waage selbst (Dienst `FFB0`, Hersteller-ID `0x28AC`), auch über ESPHome-Proxys. |
| ⚖️ **Gewicht & Körperwerte** | Gewicht, BMI, Körperfett, Körperwasser, Skelettmuskelmasse, Knochenmasse, fettfreie Masse, Grundumsatz, Puls und Impedanz. |
| 👨‍👩‍👧 **Mehrere Personen** | Jede Person ist ein eigenes Profil mit Name, Größe, Geburtsjahr, Geschlecht und ungefährem Gewicht. |
| 🎯 **Automatische Zuordnung** | Jede Messung landet ohne Rückfrage bei der Person, deren Referenzgewicht am nächsten liegt. |
| ❔ **Nicht zugeordnete Messungen** | Passt eine Messung zu niemandem, erscheint sie im Sensor „Letzte nicht zugeordnete Messung“. |
| ⏱️ **Live-Gewicht** | Der Sensor „Live-Gewicht“ zeigt den Wert, während jemand auf der Waage steht. |
| 💾 **Nichts geht verloren** | Werte überstehen Neustarts; in der Waage gespeicherte Messungen werden beim nächsten Verbinden nachgeholt. |
| 🔒 **Lokal** | Alle Daten bleiben bei dir. Die Diagnose-Daten sind geschwärzt, und beim Entfernen der Integration werden die gespeicherten Messungen gelöscht. |

> [!WARNING]
> **Die Fitdays-App muss geschlossen sein.** Solange die Hersteller-App mit der Waage verbunden ist, hält sie die Bluetooth-Verbindung, und die Waage ist für Home Assistant unsichtbar. Schließe die App (auch im Hintergrund), bevor du dich wiegst.

## `02 /` Eine Waage. Die ganze Familie.

### 👨‍👩‍👧 Personen und Zuordnung

Personen legst du als Unter-Einträge der Waage an (*Person hinzufügen*). Jede Messung wird der Person mit dem kleinsten Abstand zu ihrem Referenzgewicht zugeordnet. Referenz ist die letzte zugeordnete Messung, bei der allerersten das ungefähre Gewicht aus dem Profil. Änderst du dieses später, zählt es bis zur nächsten zugeordneten Messung wieder als Referenz. So folgt die Zuordnung auch langsamen Gewichtsänderungen.

**Beispiel:** Person A wiegt etwa 80 kg, Person B etwa 60 kg. Eine Messung mit 78,4 kg geht an Person A, eine mit 61,2 kg an Person B.

- Die **Toleranz** (Standard ±8 kg) ist nur ein Sicherheitsnetz. Liegt eine Messung außerhalb, landet sie bei *Letzte nicht zugeordnete Messung*. Passiert das dauerhaft, etwa nach einer langen Pause mit größerer Gewichtsänderung, trage im Profil der Person das aktuelle ungefähre Gewicht ein.
- Messungen **unter 20 kg** (Gegenstände, Haustiere) werden ignoriert.

### ⚖️ Sensoren je Person

Gewicht, Impedanz, Puls, BMI, Körperfett, fettfreie Masse, Körperwasser, Skelettmuskelmasse, Knochenmasse, Grundumsatz und der Zeitpunkt der letzten Messung. Hat eine Messung keine Impedanz (zum Beispiel weil man zu früh abgestiegen ist), werden Gewicht und BMI trotzdem aktualisiert; die übrigen Körperwerte bleiben auf der letzten Messung mit Impedanz stehen. Wann sie gemessen wurden, zeigt das Attribut `body_measured_at`.

Am Gerät der Waage selbst gibt es zusätzlich **Live-Gewicht** und **Letzte nicht zugeordnete Messung**.

> [!CAUTION]
> **Körperwerte sind Schätzungen, keine medizinischen Werte.** Sie beruhen auf veröffentlichten BIA-Formeln (Sun et al. 2003, Janssen et al. 2000, Katch-McArdle; Knochenmasse als 5 % der fettfreien Masse), die für eine Hand-Fuß-Messung entwickelt wurden. Die F4 misst Fuß-Fuß. Die Werte weichen von der Fitdays-App ab und ersetzen keine ärztliche Untersuchung.

### 📶 Verbindungsstrategie

Die Waage sendet nur kurz, solange sie wach ist: Wer sie antippt oder betritt, löst einen Funk-Schub von etwa 13 s aus, danach schweigt sie wieder und nimmt auch keine Verbindung an. Home Assistant gibt wiederholte, identische Funkpakete nicht weiter. Darum fragt die Integration alle 2 s ab, wann das letzte Paket der Waage gehört wurde, und verbindet sich nur, solange die Waage sendet (letztes Paket höchstens 15 s alt):

1. **Aufwachen:** Kommt nach mindestens 30 s Funkstille wieder ein Paket, wird sofort verbunden (höchstens alle 10 s), auch während der Pause nach einer Messung. Die Probe-Pause springt dabei wieder auf 30 s.
2. **Nachsehen:** Solange die Waage weiter sendet, alle 30 s. Nach Verbindungen, bei denen niemand auf der Waage stand, wächst die Pause bis auf 10 min; sobald wieder Gewicht kommt, sind es wieder 30 s.
3. **Pause:** 120 s nach einer fertigen Messung, außer die Waage wird erneut geweckt.
4. **Sitzung:** Jede Nachricht der Waage wird bestätigt, und die Nutzerdaten werden gesendet. Die Sitzung endet 3 s nach dem Ergebnis, nach 20 s ohne Gewicht oder spätestens nach 90 s. Eine laufende Verbindung wird nicht abgebrochen, wenn die Waage zwischendurch schweigt.

Scheitert der Verbindungsaufbau sofort, wird innerhalb desselben Schubs bis zu 3-mal im Abstand von mindestens 3 s erneut versucht, solange die Waage noch sendet (die Probe-Pause wird dabei nicht erneut verdoppelt). Sitzungen werden durch das Aufwachen ausgelöst; die Nachsehen-Probe greift selten, weil die Waage zwischen den Schüben schweigt. Grenze: Eine neue Messung wird erst als Aufwachen erkannt, wenn die Waage seit dem Ende der letzten Sitzung mindestens 30 s geschwiegen hat; eine frühere holt die nächste Verbindung als Verlaufseintrag nach. Ohne Verbindungsweg wird die Sitzung übersprungen und verlängert die Pause nicht. Messungen während einer Pause gehen nicht verloren: Die Waage speichert sie und liefert sie bei der nächsten Verbindung nach.

### 🔬 Protokoll

Das Bluetooth-Protokoll wurde aus einem Mitschnitt der Hersteller-App mit einer echten Waage rekonstruiert. Was belegt, was abgeleitet und was noch offen ist, steht in [docs/PROTOCOL.md](docs/PROTOCOL.md).

## `03 /` Installation

**Voraussetzungen**

- Home Assistant **2026.2.0 oder neuer** (getestet mit 2026.2.3 und 2026.12.4)
- Ein Bluetooth-Adapter, den Home Assistant nutzen kann, oder ein **ESPHome-Bluetooth-Proxy** mit aktiven Verbindungen in Reichweite der Waage – die Integration muss sich mit der Waage verbinden, das Gewicht steht nicht im Funksignal
- Eine Lepulse Lescale F4 (FI2016LB)

> [!NOTE]
> Die Waage braucht einen **aktiven (verbindungsfähigen)** Bluetooth-Proxy oder -Adapter in Reichweite. Manche Display-Boards, die als Proxy arbeiten, hören die Waage zwar, schaffen aber keine Verbindung. Dann hilft ein weiterer Proxy oder Adapter näher an der Waage. Sind mehrere verbindungsfähige Proxys in Reichweite, kommt jeder der Reihe nach an die Reihe (bis zu 8 Versuche); ein Proxy, der sich nie verbinden kann, sollte auf **passiv** gestellt werden. Die Diagnose zeigt Kandidaten, fehlgeschlagene Pfade und den genutzten Proxy der letzten Sitzung.

### Über HACS

Ab Home Assistant 2026.11 heißt HACS dort **Marketplace** und ist fest eingebaut.

[![Repository in HACS öffnen](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=magicx78&repository=ha-lepulse-scale&category=integration)

1. Öffne den Button oder füge `https://github.com/magicx78/ha-lepulse-scale` in HACS unter **Benutzerdefinierte Repositories** als Integration hinzu.
2. Suche nach **Lepulse Lescale F4** und installiere die Integration.
3. Starte Home Assistant neu.

### Von Hand

Kopiere `custom_components/lepulse_scale` nach `config/custom_components/` und starte Home Assistant neu.

### Einrichten

1. Kurz auf die Waage treten, damit sie sendet.
2. Unter **Einstellungen → Geräte & Dienste** die gefundene Waage bestätigen.
3. Für jeden Nutzer der Waage **Person hinzufügen**.

**Optionen**

- **Toleranz für die Zuordnung** (Standard 8 kg, einstellbar von 0,5 bis 20 kg)
- **Nutzerdaten an die Waage senden** (Standard an): sendet Uhrzeit und Personenprofile wie die Hersteller-App. Wahrscheinlich nötig für Impedanz und Puls; dieser Teil des Protokolls ist nur teilweise rekonstruiert.

## `04 /` Projektstand

> [!NOTE]
> **Frühe Version (0.1.x).** Die Integration ist jung, und einige Teile des Protokolls sind noch nicht ganz verstanden.

**Bereits umgesetzt:** Bluetooth-Erkennung und Einrichtungsdialog, Personenprofile mit automatischer Zuordnung, Sensoren je Person mit Wiederherstellung nach Neustart, Live-Gewicht, nicht zugeordnete Messungen, Übernahme gespeicherter Messungen, geschwärzte Diagnose, deutsche und englische Übersetzung.

**Offene Fragen:** Liefert die Waage Impedanz auch ohne die Nutzerdaten der App? Was bedeuten einige feste Bytes im Protokoll? Nutzt die Waage die Personenliste für eine eigene Erkennung? Details stehen in [docs/PROTOCOL.md](docs/PROTOCOL.md#open-questions).

➡️ [Änderungsprotokoll](CHANGELOG.md) · [Releases](https://github.com/magicx78/ha-lepulse-scale/releases)

## `05 /` Mitmachen

**Du hast eine Lescale F4 oder eine verwandte ICOMON-Waage – oder möchtest mit uns lernen?** Wir freuen uns über Unterstützung jeder Art.

- 🐛 **Fehler gefunden?** [Erstelle ein Issue](https://github.com/magicx78/ha-lepulse-scale/issues/new) und beschreibe, was passiert ist.
- 💡 **Eine Idee oder Verbesserung?** Teile sie in einem [Issue](https://github.com/magicx78/ha-lepulse-scale/issues).
- 🔧 **Du möchtest Code oder Dokumentation beitragen?** Ein [Pull Request](https://github.com/magicx78/ha-lepulse-scale/pulls) ist willkommen.
- 🧪 **Du testest mit einer anderen Waage?** Deine Erfahrungen helfen uns, das Protokoll besser zu verstehen. Bitte teile dabei keine echten Gesundheitsdaten.

Wir sind keine Profis und behaupten auch nicht, dass schon alles perfekt ist. Wir lernen mit jedem Beitrag dazu und freuen uns über einen respektvollen Austausch. 💚

### Danksagung

Die Protokoll-Fakten stammen aus einem HCI-Mitschnitt der Hersteller-App und wurden mit den öffentlichen Beschreibungen verwandter ICOMON-Waagen in [openScale](https://github.com/oliexdev/openScale) (`RunstarR6Handler.kt`) und [ble-scale-sync](https://github.com/KristianP26/ble-scale-sync) (`robi-s9.ts`) verglichen. Beide stehen unter GPL-3.0; Code wurde daraus nicht übernommen. Dieses Projekt steht unter der MIT-Lizenz.

## `06 /` Links

| | |
| :--- | :--- |
| 🔬 **Protokoll** | [docs/PROTOCOL.md](docs/PROTOCOL.md) |
| 📝 **Was sich geändert hat** | [CHANGELOG.md](CHANGELOG.md) |
| 🐛 **Fehler & Ideen** | [GitHub Issues](https://github.com/magicx78/ha-lepulse-scale/issues) |
| 📦 **Versionen** | [GitHub Releases](https://github.com/magicx78/ha-lepulse-scale/releases) |
| ⚖️ **Lizenz** | [LICENSE](LICENSE) |

## English

Local Bluetooth integration for the **Lepulse Lescale F4** body scale (ICOMON FI2016LB, Fitdays app family), via a local adapter or ESPHome Bluetooth proxies, no cloud. It provides weight and estimated body composition per person. Every weigh-in is assigned automatically to the person with the closest reference weight (tolerance ±8 kg, weigh-ins under 20 kg ignored); others go to *Last unassigned measurement*. **Close the Fitdays app** before weighing, otherwise it holds the connection and the scale is invisible to Home Assistant. Body values are estimates from published BIA equations, not medical data. Install via HACS as a custom repository (category *Integration*), then add one person per user. The scale needs an active (connectable) Bluetooth proxy or adapter in range; some display boards acting as proxies hear the scale but fail to connect. With several connectable proxies in range the integration gives each a turn (up to 8 attempts); a proxy that never connects should be made passive. Protocol details: [docs/PROTOCOL.md](docs/PROTOCOL.md).

---

<p align="center"><strong>OPEN SOURCE · VIBE CODING · COMMUNITY</strong><br>Mit Neugier entwickelt. Gemeinsam besser gemacht. 💚</p>
