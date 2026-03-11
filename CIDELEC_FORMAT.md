# Cidelec .cid File Format Specification

Reverse-engineered from a Cidelec Hypnea 20 PSG recording (firmware/software
version 2013014, treatment version Jun 2020).

The reverse-engineer was performed using a single `.cid` file, with no access to Cidelec software and under no licence agreement.

## Overview

The `.cid` file is a flat archive container used by Cidelec polysomnography
(PSG) devices (notably the **Hypnea 2 / Hypnea 20** series). It bundles
together raw signal data, derived/processed signals, analysis results,
configuration, and metadata into a single file.

The format is essentially a sequence of named sub-file entries, each
containing raw binary or text data. There is no central directory or index
table — entries are located by scanning for `idcid` markers.

## File Structure

```
┌─────────────────────────────────────────┐
│ Global Header (532 bytes)               │
├─────────────────────────────────────────┤
│ Entry: <basename>.dat    (config text)  │
├─────────────────────────────────────────┤
│ Entry: <basename>.result (results text) │
├─────────────────────────────────────────┤
│ Entry: <basename>        (index/empty)  │
├─────────────────────────────────────────┤
│ Entry: <basename>.ABD    (signal data)  │
├─────────────────────────────────────────┤
│ Entry: <basename>.ABD16  (signal data)  │
├─────────────────────────────────────────┤
│ ...hundreds more entries...             │
├─────────────────────────────────────────┤
│ Entry: <basename>.xxx    (signal data)  │
└─────────────────────────────────────────┘
```

## Global Header

| Offset | Size | Description                              |
| ------ | ---- | ---------------------------------------- |
| 0x000  | 9    | Magic string: `CIDELEC01`                |
| 0x009  | 11   | Null padding                             |
| 0x014  | 2    | Unknown field (observed value: `0x0200`) |
| 0x016  | 2    | Marker: `__` (0x5F5F)                    |
| 0x018  | 48   | Null padding                             |
| 0x048  | 2    | Marker: `__` (0x5F5F)                    |
| 0x04A  | 458  | Null padding                             |
| 0x214  | —    | First entry begins here                  |

Total global header size: **532 bytes** (0x214).

The global header is mostly empty. The magic `CIDELEC01` identifies the file
format. The two `__` markers at offsets 0x16 and 0x48 may delimit reserved
header regions. Their purpose is unknown.

## Entry Structure

Every entry has a **fixed 55-byte header**, regardless of filename length:

```
Offset  Size  Description
──────  ────  ──────────────────────────────────────────────────
+0      5     Entry marker: ASCII "idcid"
+5      5     Null bytes (0x00 × 5)
+10     var   Null-terminated filename (e.g. "<basename>.ABD\0")
+10+N+1 pad   Padding (uninitialized; garbage from previous I/O buffers)
+47     4     Entry type magic (see below)
+51     4     Data payload size in bytes (big-endian uint32)
+55     var   Data payload (size given by field at +51)
```

The filename at offset +10 is null-terminated and variable-length. The padding
between the end of the filename and offset +47 contains no meaningful data
(typically leftover bytes from the internal write buffer — fragments of
previous filenames or other data). Maximum observed filename length: 29 chars
(+ null terminator), leaving a minimum of 7 bytes of padding.

### Entry Type Magic (+47)

| Magic         | Meaning            | Notes                                         |
| ------------- | ------------------ | --------------------------------------------- |
| `cd ca 00 00` | Signal/binary data | Used for all signal channels and derived data |
| `ab ba dc 00` | Configuration text | Seen only on the first `.dat` entry           |
| `00 00 00 00` | Results text       | Seen only on the first `.result` entry        |

Note: When the same sub-file name appears multiple times (e.g., a second copy
of `.dat`), later copies use the standard `cdca0000` magic.

### Data Size (+51)

4 bytes, **big-endian unsigned 32-bit integer**. This is the exact number of
bytes in the data payload that follows at offset +55. The next entry's `idcid`
marker immediately follows the payload (there is no inter-entry padding).

## Sub-file Categories

The base filename (without extension) matches the recording file name (e.g.
`xxxx01234yyy`). The extension identifies the content:

### Configuration & Metadata

| Extension  | Content                   | Format                        |
| ---------- | ------------------------- | ----------------------------- |
| `.dat`     | Recording configuration   | Text (CR+LF), key-value pairs |
| `.result`  | Analysis results summary  | Text (CR+LF), key-value pairs |
| `.exg`     | EXG channel definitions   | Text (CR+LF), structured      |
| `.heu`     | Timestamps                | Text                          |
| `.idt`     | Patient identification    | Text                          |
| `.evr`     | Event list                | Text                          |
| `.evrronf` | Snoring events            | Text                          |
| `.evx###`  | Extended events (by code) | Text                          |

### Primary Signal Channels (Raw Acquisition)

These are the channels acquired directly from the device sensors:

| Extension           | Signal                   | Sample Rate | Format           | Notes                            |
| ------------------- | ------------------------ | ----------- | ---------------- | -------------------------------- |
| `.EE1`–`.EE6`       | EEG                      | 256 Hz      | 8-bit unsigned   | 6 EEG channels                   |
| `.EE#_16b_125Hz`    | EEG                      | 128 Hz      | 16-bit LE signed | Same channels, higher resolution |
| `.OO1`–`.OO2`       | EOG                      | 256 Hz      | 8-bit unsigned   | 2 EOG channels                   |
| `.OO#_16b_125Hz`    | EOG                      | 128 Hz      | 16-bit LE signed | Same, higher resolution          |
| `.OO3`              | ECG                      | 256 Hz      | 8-bit unsigned   | ECG (mapped to voie9)            |
| `.EM1`–`.EM3`       | EMG                      | 128 Hz      | 8-bit unsigned   | 3 EMG channels                   |
| `.EM#_16b_250Hz`    | EMG                      | 256 Hz      | 16-bit LE signed | Same, higher resolution          |
| `.EM#_16b_250Hz256` | EMG                      | 256 Hz      | 16-bit LE signed | Duplicate/variant                |
| `.ABD`              | Abdominal effort         | 8 Hz        | 8-bit unsigned   | RIP belt                         |
| `.THO`              | Thoracic effort          | 8 Hz        | 8-bit unsigned   | RIP belt                         |
| `.SPR`              | Snoring sound            | 8 Hz        | 8-bit unsigned   | Microphone                       |
| `.SO1`              | SpO2 waveform            | 8 Hz        | 8-bit unsigned   | Plethysmogram                    |
| `.SO2`              | SpO2 waveform 2          | 8 Hz        | 8-bit unsigned   | Secondary pleth                  |
| `.SAT`              | SpO2 saturation          | 1 Hz        | 8-bit unsigned   | Percentage (see calibration)     |
| `.FCA`              | Heart rate (oximeter)    | 1 Hz        | 8-bit unsigned   | BPM, raw value                   |
| `.FC1`              | Heart rate (ECG-derived) | 1 Hz        | 8-bit unsigned   | BPM                              |
| `.POS`              | Body position            | 1/60 Hz     | 8-bit unsigned   | Position code (see below)        |
| `.ELP`              | Nasal flow (thermistor)  | 64 Hz       | 8-bit unsigned   | Thermistor signal                |
| `.NAS16_128`        | Nasal pressure           | 128 Hz      | 16-bit LE signed | Nasal cannula                    |
| `.RNS`              | Snoring (detailed)       | ~7 Hz       | 8-bit unsigned   | Higher-resolution snoring        |

### Derived / Processed Channels

These are computed by the Cidelec software from the primary channels:

| Extension                       | Content                 | Notes                  |
| ------------------------------- | ----------------------- | ---------------------- |
| `.ABD16`, `.THO16`              | Effort at 16 Hz         | Upsampled/interpolated |
| `.ABD16_32`, `.THO16_32`        | Effort at 32 Hz         | Further upsampled      |
| `.abdfiltre`, `.thofiltre`      | Filtered effort         | Bandpass-filtered      |
| `.abdmean`, `.thomean`          | Mean effort             | Running average        |
| `.abdperiod`, `.thoperiod`      | Respiratory period      | Cycle timing           |
| `.abdval`, `.thoval`            | Effort amplitude        | Cycle-by-cycle         |
| `.abdvalcycle`, `.thovalcycle`  | Cycle values            | Per-cycle metrics      |
| `.abdrec`, `.thorec`            | Rectified effort        | Full-wave rectified    |
| `.abdT`, `.thoT`                | Effort trend            | Low-rate trend         |
| `.abdecminmax`, `.thoecminmax`  | Min/max envelope        | Envelope detection     |
| `.debitsangle`, `.debitsangle2` | Flow angle              | Phase analysis         |
| `.dephasage`, `.dephasaget`     | Phase shift (tho-abd)   | Respiratory paradox    |
| `.dephasign`                    | Phase sign              | Direction of paradox   |
| `.PHASEabd`, `.PHI_tho_abd`     | Phase analysis          | Tho/abd relationship   |
| `.DFI`, `.DFX`, `.DFY`          | Flow indices            | Derived flow metrics   |
| `.DFIdeg`, `.DFIdegtxt`         | Flow index (degrees)    | Angle-based flow       |
| `.INSPEXP`                      | Insp/Exp ratio          | I:E timing             |
| `.IEX`                          | I/E index               | Per-breath             |
| `.FI1`, `.FI2`, `.FIE`          | Flow integral           | Tidal volume proxy     |
| `.FIEC`, `.FIE_CUM`, `.FIE_VAR` | Cumulative flow         | Running integrals      |
| `.FRP`, `.FRP8`, `.FRPmoy`      | Respiratory frequency   | Computed from flow     |
| `.sprfilt08d`, `.spr16g`        | Filtered snoring        | Processed snoring      |
| `.sprperiod`, `.sprT`           | Snoring period/trend    | Snoring analysis       |
| `.ANAL_RON`                     | Snoring analysis        | Detailed ronchopathy   |
| `.D_COUPE0/1/2`                 | Epoch analysis          | 30s epoch cuts         |
| `.COR_STA`                      | Sleep stage correlation | Staging data           |
| `.STA`, `.STD`, `.STE`          | Sleep staging           | Hypnogram              |
| `.EVSIFILO`                     | Event-based analysis    | Event markers          |
| `.IS1`, `.IS2`                  | Impedance status        | Electrode quality      |
| `.etat_is1`, `.ETAT_is2`        | Impedance state         | Detailed impedance     |
| `.caract`                       | Characteristics         | Signal properties      |
| `.batt`                         | Battery level           | Device battery         |
| `.BCA`, `.BCB`, `.BCC`          | Oximeter battery        | BCI oximeter status    |

### EEG-Specific Derived Channels

| Extension     | Content                           |
| ------------- | --------------------------------- |
| `.EC1`–`.EC6` | EEG compressed/downsampled (8 Hz) |
| `.EF1`–`.EF6` | EEG filtered                      |
| `.AL1`–`.AL6` | EEG alpha band                    |
| `.AE1`–`.AE6` | EEG arousal events                |
| `.AM1`        | EEG artifact/movement             |
| `.AO1`        | EOG artifact/eye movement         |
| `._E1`–`._E6` | EEG derived (unknown)             |
| `._A1`–`._A6` | EEG derived (unknown)             |

### Graphical / Report Data

| Extension                 | Content                    |
| ------------------------- | -------------------------- |
| `.GRAPHBILAN`             | Summary graph (bitmap)     |
| `.HISTOSAT`               | SpO2 histogram (bitmap)    |
| `.HIST_RES`               | Results histogram (bitmap) |
| `.TENVELOP`, `.TENVELOP2` | Trend envelope             |
| `.pdf`                    | Embedded PDF report        |

### Positional / Oximetry Derived

| Extension                                         | Content                    |
| ------------------------------------------------- | -------------------------- |
| `.POSAPNEE`                                       | Apnea by position          |
| `.POSDESAT`                                       | Desaturation by position   |
| `.POSETUDE`                                       | Study position summary     |
| `.PPA`, `.ppam`                                   | Positive pressure analysis |
| `.ppp`, `.PPPtemp`                                | Positive pressure          |
| `.PPR`, `.PPM`                                    | Pressure-related           |
| `.desat4`, `.desata3pourcent`, `.desata4pourcent` | Desaturation events        |
| `.seuildesat`                                     | Desaturation threshold     |

### Other / Unknown

| Extension                      | Content (guessed)                                 |
| ------------------------------ | ------------------------------------------------- |
| `.ACT`, `.ACV`, `.ACB`         | Actimetry/activity                                |
| `.HPP`                         | Hypopnea events                                   |
| `.RPP`                         | Respiratory events                                |
| `.LDR`                         | Light detector                                    |
| `.LIM`                         | Limitation events                                 |
| `.MEV`, `.MEVH`, `.MEVRON`     | Micro-arousal events (see Event Format)           |
| `.MPJ`, `.MPJ1`                | Leg movement events (see Event Format)            |
| `.M1V`                         | Candidate micro-arousals (includes sub-threshold) |
| `.CRR`                         | Cardiac rhythm                                    |
| `.FMA`                         | Frequency analysis                                |
| `.VMN`, `.VSA`, `.VSO`, `.VSP` | Visualization data                                |
| `.x00`–`.x78`, `.xxx`          | Extended/auxiliary channels                       |
| `.nettoy`                      | Signal cleanup markers                            |
| `.rapacqfait`                  | Acquisition status                                |

## Data Encoding

### 8-bit Channels

Raw samples are stored as **unsigned bytes** (0–255).

- **AC-coupled signals** (EEG, EOG, ECG, EMG, respiratory effort, flow):
  baseline is centered at **128**. Values above 128 represent positive
  deflection, below 128 negative.
- **DC / positive-only signals** (SpO2, heart rate, snoring amplitude):
  values represent the raw measurement. Zero typically means no valid reading
  (sensor disconnected or acquisition not started).

### 16-bit Channels

Raw samples are stored as **signed 16-bit little-endian integers** (int16,
range −32768 to +32767). Baseline for AC signals is centered at **0**.

### Sample Rate Determination

The sample rate is **not explicitly stored** per channel in the entry header.
It must be deduced from the data size and the recording duration:

```
sample_rate = data_size_bytes / (duration_seconds × bytes_per_sample)
```

Where `bytes_per_sample` is 1 for 8-bit channels, 2 for 16-bit channels.
The result should be snapped to the nearest standard power-of-2 rate (within
~10% tolerance), as small rounding discrepancies may arise from recordings that
end mid-second.

Typical sample rates (observed in a Hypnea 20 PSG recording):

| Rate    | Channels                                              |
| ------- | ----------------------------------------------------- |
| 256 Hz  | EEG/EOG 8-bit, ECG, EMG 16-bit                        |
| 128 Hz  | EEG/EOG 16-bit, EMG 8-bit, nasal pressure 16-bit      |
| 64 Hz   | Nasal flow (thermistor)                               |
| 8 Hz    | Respiratory effort (THO, ABD), snoring, SpO2 waveform |
| 1 Hz    | SpO2 (SAT), heart rate (FCA, FC1)                     |
| 1/60 Hz | Body position (1 sample per minute)                   |

The `.exg` sub-file and the `FrequenceEEG125` metadata field provide
confirmation of the EEG ADC rate (128 Hz). Note that 8-bit EEG channels (`.EE*`)
are stored at 256 Hz (2× the ADC rate), while 16-bit channels
(`.EE*_16b_125Hz`) are stored at 128 Hz.

## Physical Calibration

### Electrophysiological Channels (EEG, EOG, ECG, EMG)

The `.exg` sub-file specifies calibration per channel:

```
-voie1:O/Nom=F4-A1/type=EEG/T=20000/F=128/Vcc=120/Vccmax=814/12bits/fs=128/MONO/PRD002/
```

Key parameters:
- **Nom**: Channel label (e.g. `F4-A1`)
- **type**: Signal type (`EEG`, `EOG`, `EMG`)
- **Vcc**: Full-scale voltage in µV. For 8-bit data, the physical range is
  `[-Vcc, +Vcc]` mapped to digital `[0, 255]` (centered at 128). For 16-bit
  data, the range is `[-Vcc, +Vcc]` mapped to `[-32768, +32767]`.
- **Vccmax**: Maximum possible full-scale (hardware limit)
- **T**: Time constant in ms (high-pass filter, e.g. 20000 = 0.008 Hz)
- **F** / **fs**: Sampling frequency in Hz
- **12bits**: ADC resolution (internal, before 8-bit compression or 16-bit storage)

Observed Vcc values:

| Type | Vcc (µV) | Physical Range |
| ---- | -------- | -------------- |
| EEG  | 120      | ±120 µV        |
| EOG  | 200      | ±200 µV        |
| ECG  | 1000     | ±1000 µV       |
| EMG  | 20       | ±20 µV         |

### EEG Channel Mapping

The electrophysiological channel mapping follows from the `.exg` voie numbering
and the `ChoixEXGPRD` configuration field:

| Voie | Sub-file (8-bit) | Sub-file (16-bit) | Label   | Type |
| ---- | ---------------- | ----------------- | ------- | ---- |
| 1    | `.EE1`           | `.EE1_16b_125Hz`  | F4-A1   | EEG  |
| 2    | `.EE2`           | `.EE2_16b_125Hz`  | C4-A1   | EEG  |
| 3    | `.EE3`           | `.EE3_16b_125Hz`  | O2-A1   | EEG  |
| 4    | `.EE4`           | `.EE4_16b_125Hz`  | F3-A2   | EEG  |
| 5    | `.EE5`           | `.EE5_16b_125Hz`  | C3-A2   | EEG  |
| 6    | `.EE6`           | `.EE6_16b_125Hz`  | O1-A2   | EEG  |
| 7    | `.OO1`           | `.OO1_16b_125Hz`  | OG-A1   | EOG  |
| 8    | `.OO2`           | `.OO2_16b_125Hz`  | OD-A1   | EOG  |
| 9    | `.OO3`           | (none)            | ECG     | ECG  |
| 10   | `.EM1`           | `.EM1_16b_250Hz`  | Menton1 | EMG  |
| 11   | `.EM2`           | `.EM2_16b_250Hz`  | Menton2 | EMG  |
| 12   | `.EM3`           | `.EM3_16b_250Hz`  | Jmb3    | EMG  |

The `ChoixEXGPRD` field (e.g., `AASM6/1ECG/2EMG/EMG3/`) indicates the
montage: AASM standard with 6 EEG, 1 ECG, 2 chin EMG + 1 leg EMG.

### SpO2 (SAT Channel)

SpO2 values are stored as raw bytes. The conversion to percentage is
approximately:

```
SpO2% ≈ value × 100 / 255
```

For example, an awake SpO2 of 98% corresponds to stored values of ~250.
Zero values indicate no valid reading (sensor off or poor signal).

### Heart Rate (FCA Channel)

Heart rate values appear to be stored directly as BPM in the raw byte value.
Zero values indicate no valid reading.

### Body Position (POS Channel)

Position is encoded as an integer code:

| Value | Position (likely)      |
| ----- | ---------------------- |
| 0     | Unknown / transitional |
| 1     | Left                   |
| 2     | Right                  |
| 3     | Supine (dorsal)        |
| 4     | Prone (ventral)        |

(Position mapping may vary depending on sensor configuration. The
`nombre_positions:4/1` and `lateralite:0` fields may control this.)

## Configuration Text Format (.dat)

The `.dat` sub-file contains the complete recording configuration as a
text file with CR+LF line endings. Format:

```
-key:value
```

Section headers appear as bare lines:
```
CONFIGURATION
IDENTIFICATION
ETALONNAGE
STOCKAGE_FIN
ACQUISITION
TRAITEMENT
```

### Key Configuration Fields

| Field                          | Description                       | Example                 |
| ------------------------------ | --------------------------------- | ----------------------- |
| `DateEnregistrement`           | Recording date/time               | `DD/MM/YYYY/HH/MM/SS`   |
| `MaterielUtilise`              | Device model + serial             | `HYP20___NS:<serial>`   |
| `Type_enregistrement`          | Recording type                    | `PSG`                   |
| `FrequenceEEG125`              | EEG sample rate                   | `128.0000`              |
| `ChoixEXGPRD`                  | EXG montage                       | `AASM6/1ECG/2EMG/EMG3/` |
| `HEURE_DEBUT` / `MINUTE_DEBUT` | Acquisition start time            | `23` / `30`             |
| `HEURE_FIN` / `MINUTE_FIN`     | Acquisition end time              | `7` / `30`              |
| `DUREE_HEURE` / `DUREE_MINUTE` | Duration                          | `8` / `0`               |
| `numero_serie`                 | Device serial number              | (integer)               |
| `nombre_eeg`                   | Number of EEG channels            | `8`                     |
| `nombre_eog`                   | Number of EOG channels            | `8`                     |
| `nombre_emg`                   | Number of EMG channels            | `8`                     |
| `taille` / `poids`             | Patient height (cm) / weight (kg) | (integers)              |
| `Nom` / `prenom`               | Patient name (Base64-encoded)     | (Base64 string)         |
| `infos_patient_codees`         | Whether patient info is encoded   | `O` (=Oui/Yes)          |

### Patient Information Encoding

When `infos_patient_codees:O`, patient-identifying fields (`Nom`, `prenom`,
`jour_de_naissance`, etc.) are Base64-encoded for privacy. Decode with
standard Base64 to recover the original values.

## Results Text Format (.result)

The `.result` sub-file contains the analysis summary. Fields use the same
`-key:value` format. Key metrics include:

| Field                             | Description                | Unit              |
| --------------------------------- | -------------------------- | ----------------- |
| `Tst`                             | Total Sleep Time           | minutes           |
| `Pts`                             | Period of total sleep      | minutes           |
| `TEv`                             | Wake time                  | minutes           |
| `TSp`                             | REM sleep time             | minutes           |
| `TN1` / `TN2` / `TN3`             | N1/N2/N3 sleep time        | minutes           |
| `%TSp` / `%TN1` / `%TN2` / `%TN3` | Percentage of sleep stages | %                 |
| `NA` / `IA`                       | Apnea count / index        | count / events/hr |
| `NRx` / `IRx`                     | Hypopnea count / index     | count / events/hr |
| `IAH` (computed: IA+IRx)          | AHI                        | events/hr         |
| `Sao2_eveil`                      | Awake SpO2                 | %                 |

Position-specific variants use suffixes: `Dv` (dorsal), `Lg` (left),
`Ld` (right), `Dd` (other); sleep-stage variants: `N1`, `N2`, `N3`,
`Sp` (REM), `Ev` (wake).

## Event Sub-files

### Micro-arousals (.MEV)

The `.MEV` sub-file contains auto-scored micro-arousal events as plain text,
one event per line:

```
start_sample  duration_samples  type
```

**Important**: The sample units are **not** necessarily the EEG sample rate.
Each event file uses the sample clock of the channel it was derived from:

| Event file | Derived from        | Observed clock |
| ---------- | ------------------- | -------------- |
| `.MEV`     | Flow analysis (ELP) | 64 Hz          |
| `.MPJ`     | Effort/EMG          | 8 Hz           |

Since the reference clock is not stored in the file, it must be deduced. The
reliable method is to find the standard rate (from the set 1, 2, 4, 8, 16, 32,
64, 128, 256) that makes the last event's timestamp fall within (but close to
the end of) the recording duration:

```
for each candidate_rate in standard_rates:
    last_event_sec = max_sample / candidate_rate
    if last_event_sec <= recording_duration:
        pick the rate that maximises last_event_sec
```

Observed event types for MEV:
- **0**: Standard micro-arousal
- **3**: Micro-arousal associated with a respiratory event

Related sub-files:
- `.MEVH`: Nearly identical to `.MEV` (possibly after post-processing filter)
- `.MEVRON`: Micro-arousals associated with snoring only
- `.M1V`: Candidate/sub-threshold arousals (superset of `.MEV`)

### Leg Movements (.MPJ)

Same text format as `.MEV`, with an additional fourth column:

```
start_sample  duration_samples  col3  col4
```

Times are in the channel's own sample clock (observed: 8 Hz). The third and
fourth columns appear to encode event classification (e.g., isolated vs.
periodic).

### Hypnogram (.STD)

The `.STD` sub-file contains the sleep staging (hypnogram) as plain text.

- First line: a header value (observed: `1282`; interpretation uncertain —
  possibly epoch duration in flow-channel sample units, i.e. 1282/64 ≈ 20s,
  or an internal reference count)
- Subsequent lines: one integer per epoch, representing the sleep stage

The epoch duration is **30 seconds** (standard AASM), consistent with the
`.dat` field `nombre_page_minute:2` (2 display pages per minute = 30s pages).
The hypnogram may not span the full recording duration — the auto-scorer
produces a fixed number of epochs that may be shorter than the total recording.
It also continues scoring past electrode removal, so late epochs may contain
invalid staging.

Stage codes:

| Value | Stage                     |
| ----- | ------------------------- |
| 0     | Not scored / start        |
| 1     | Transitional / movement   |
| 2     | N3 (deep/slow-wave sleep) |
| 3     | N2 (light sleep)          |
| 4     | N1 (drowsy)               |
| 5     | REM                       |
| 6     | Wake                      |

Related sub-file `.STE` contains a simplified version at half resolution
(one value per minute).

## Notes

- **Byte order**: The data size field is big-endian. Signal samples in 16-bit
  channels are little-endian. This mix suggests the header was designed for a
  big-endian or network-order convention, while the signal data follows x86
  native byte order.

- **Duplicate entries**: Some sub-files appear twice (e.g., `.dat`, `.result`).
  The second copy may be a backup or updated version. A `dat - copie` entry
  was also observed.

- **File size**: A typical overnight PSG recording produces a ~400 MB `.cid`
  file. The bulk of the size comes from the many derived/processed channels.
  The raw physiological signals alone total ~140 MB.

- **No central index**: To enumerate all entries, one must scan the entire file
  for `idcid` markers. This is straightforward but requires reading the full
  file.

- **Software versions**: The `VersionInit`, `VersionDossier`, and
  `Version_traitement` fields track firmware and software versions. The format
  may vary across versions.

---

*Reverse-engineered March 2026 from a single Hypnea 20 PSG recording.
Some interpretations (especially position codes and less common sub-file
types) are approximate and may vary with device configuration or software
version.*
