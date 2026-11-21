# Lescale F4 BLE protocol (ICOMON FI2016LB)

Derived from an HCI snoop of the vendor app (Fitdays) with a real scale:
7 connections, 623 protocol frames. The capture itself contains personal
health data and is **not** part of this repository. `scripts/verify_capture.py`
re-checks this document against a local capture.

Status legend: **confirmed** = holds for every captured frame and/or was
cross-checked against the vendor app display; **inferred** = consistent with
all captured frames, meaning derived from context; **unknown** = copied
constant.

## Advertising and GATT

| Item | Value |
| --- | --- |
| Local name | `F4` |
| Service UUIDs | `0xFFB0` (data), `0x1530` (DFU, unused) |
| Manufacturer data | company id `0x28AC`, payload starts with the MAC reversed |
| Weight in advertisement | none, a GATT connection is required |
| `FFB1` (handle 0x1D) | write with response, host -> scale |
| `FFB2` (handle 0x1F) | notify, live weight `A2` |
| `FFB3` (handle 0x22) | indicate, `A0`/`A1`/`A3`/`A4` |
| DIS | model `FI2016`, manufacturer `ICOMON`, firmware `B1.0.2` |

## Frame

Always 20 bytes: `[seq][len][part][type][payload…][trailer]`

* `len` = number of bytes from `type` to the last payload byte (**confirmed**).
* `part` = `00` in all captured frames.
* trailer low 5 bits = `sum(bytes[3..18]) & 0x1F` (**confirmed**, 623/623
  frames). The top 3 bits are flags; all zero in the capture (kg display).
  Other scales of this family use `0x20` for "display pounds".
* Weights are u24 big endian grams, masked with `0x07FFFF`.

### Sequence numbers

* Host frames: counter per connection, starting at `00`, +1 per write
  (**confirmed**).
* Scale: `A0` and `A2` share one counter; `A1`, `A3`, `A4` use a second
  counter (`A1`=0, then 1, 2, …). Retransmissions keep their number.

## Scale -> host

| Type | Layout (byte index in the frame) | Status |
| --- | --- | --- |
| `A1` device info | payload 7 bytes, meaning unknown | ack required |
| `A0` ack | `[4]` = seq of the host frame being acknowledged | confirmed |
| `A2` live | `[4]` state (`01` measuring, `02` settling, `04` locked), `[6..8]` grams | confirmed |
| `A3` result | `[4]` status (`00`), `[5..7]` grams, `[8]` pulse bpm (0 = none), `[9..10]` impedance Ω u16 BE (0 = none) | confirmed (weight of a captured `A3` cross-checked against the vendor app display) |
| `A4` history | `[4..7]` unix time u32 BE, `[8]` status, `[9..11]` grams, `[12]` pulse, `[13..14]` impedance | confirmed layout, scale clock set by `B1` |

`A1`, `A3` and `A4` are repeated by the scale until acknowledged. After an
`A4` was acknowledged it did not reappear in later connections, so the ack
retires stored records.

## Host -> scale

### `B0` acknowledgement (confirmed)

`[seq] 03 00 b0 [seq of acked frame] 00 … [trailer]`

### `B1` clock + current user (structure confirmed, semantics inferred)

```
[seq] 10 00 b1 TT TT TT TT  OO OO  SS  HH WW WW XA  FF  1d 4c 0b [trailer]
```

| Field | Meaning | Evidence |
| --- | --- | --- |
| `TT` u32 | unix time, UTC | equals the capture clock (UTC) within 3 s, increases 1/s between frames |
| `OO` i16 | UTC offset in minutes | `00 3c` = +60 = CET at capture time (inferred) |
| `SS` | user slot | always `01` |
| `HH` | height cm | plausible value, matches first entry of `B2` |
| `WW` u16 | last weight in 10 g | changed to the new result right after each `A3` (new weight / 10 g, rounded) |
| `XA` | bit 7 sex (1 = male), bits 0–6 age | consistent with `B2`; in line with other ICOMON models |
| `FF` | flags, `2f` normally, `2b` when `WW` = 0 | bit 2 assumed "weight valid" |
| `1d 4c 0b` | **unknown**, constant in all 49 frames | copied |

### `B2` user list (structure confirmed, semantics inferred)

```
[seq] 0e 00 b2 NN  (HH WW WW XA) × NN  00 … [trailer]
```

`NN` = number of entries (3 in the capture), each entry encoded like the user
part of `B1`.

All 17 `B0`, 49 `B1` and 34 `B2` frames of the capture are rebuilt
byte-for-byte by `protocol.build_ack/build_user_info/build_user_list`.

### App behaviour

1. CCCD `FFB3` := `02 00` (indications), CCCD `FFB2` := `01 00` (notify)
2. scale sends `A1` -> app `B0`
3. app alternates `B1` and `B2` about 5 times each; every frame is answered
   by `A0`
4. after a weigh-in: `A3` -> `B0`, then a new `B1`/`B2` with the new weight
5. the scale ends the link itself about 10 s later (HCI reason 0x08)

## Open questions

* Does the F4 deliver **impedance** without `B1`/`B2`? Every captured session
  sent them; impedance (and pulse) appeared only in the two sessions where `A3`
  came ≥ 25 s after connecting. The three sessions with `A3` after 5–12 s had
  weight only, despite `B1`. So standing time matters; whether `B1` is needed
  as well is unproven.
  Related models (Lescale F4P, Hoffen HO-36) measure impedance only after a
  user frame. The integration therefore sends `B1`/`B2` by default; it can be
  switched off in the options for testing.
* Meaning of the `A1` payload, the `B1` tail `1d 4c 0b` and the `FF` flags.
* Whether the scale uses `B2` for its own user recognition.
