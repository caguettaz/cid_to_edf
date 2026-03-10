# cid_to_edf

Convert Cidelec `.cid` polysomnography recordings to standard [EDF](https://www.edfplus.info/) format.

The `.cid` format is proprietary to [Cidelec](https://www.cidelec.net/) and used by their **Hypnea** series PSG devices. This tool reverse-engineers the format and extracts the raw physiological signals into an open, widely-supported EDF file.

The reverse-engineer was performed using a single `.cid` file, with no access to Cidelec software and under no licence agreement.

## Features

- Extracts all primary signal channels (EEG, EOG, ECG, EMG, respiratory, SpO2, etc.)
- Prefers high-resolution 16-bit channels when available (EEG at 128 Hz, EMG at 256 Hz)
- Includes scored events as signal channels:
  - **Micro-arousals** (from `.MEV`)
  - **Leg movements** (from `.MPJ`)
  - **Sleep staging / hypnogram** (from `.STD`)
- Reads channel calibration from the embedded `.exg` configuration
- Parses recording metadata (date, duration, device info)

## Usage

```
python3 cid_to_edf.py recording.cid
```

This produces `recording.edf` in the same directory.

### Options

```
python3 cid_to_edf.py recording.cid -o output.edf   # custom output path
python3 cid_to_edf.py recording.cid --8bit           # use 8-bit channels (256 Hz EEG/EOG)
```

## Requirements

- Python 3.7+
- NumPy

```
pip install numpy
```

## Output Channels

| Channel                                      | Source           | Rate   | Format                           |
| -------------------------------------------- | ---------------- | ------ | -------------------------------- |
| EEG F4-A1, C4-A1, O2-A1, F3-A2, C3-A2, O1-A2 | `.EE*_16b_125Hz` | 128 Hz | 16-bit                           |
| EOG OG-A1, OD-A1                             | `.OO*_16b_125Hz` | 128 Hz | 16-bit                           |
| ECG                                          | `.OO3`           | 256 Hz | 8-bit                            |
| EMG Menton1, Menton2, Jmb3                   | `.EM*_16b_250Hz` | 256 Hz | 16-bit                           |
| Nasal Pressure                               | `.NAS16_128`     | 128 Hz | 16-bit                           |
| Thoracic / Abdominal effort                  | `.THO`, `.ABD`   | 8 Hz   | 8-bit                            |
| Snoring                                      | `.SPR`           | 8 Hz   | 8-bit                            |
| SpO2 waveform                                | `.SO1`           | 8 Hz   | 8-bit                            |
| SpO2                                         | `.SAT`           | 1 Hz   | 8-bit                            |
| Heart Rate                                   | `.FCA`           | 1 Hz   | 8-bit                            |
| Body Position                                | `.POS`           | 1 Hz   | upsampled                        |
| Flow (thermistor)                            | `.ELP`           | 64 Hz  | 8-bit                            |
| Micro-arousal                                | `.MEV`           | 1 Hz   | binary 0/1                       |
| Leg movement                                 | `.MPJ`           | 1 Hz   | binary 0/1                       |
| Sleep stage                                  | `.STD`           | 1 Hz   | W=0, REM=-1, N1=-2, N2=-3, N3=-4 |

With `--8bit`, EEG/EOG channels are exported at 256 Hz (8-bit) and EMG at 128 Hz (8-bit) instead.

## Format Documentation

See [CIDELEC_FORMAT.md](CIDELEC_FORMAT.md) for a detailed reverse-engineered specification of the `.cid` file format, including:

- File and entry header structure
- Complete list of sub-file types (364 observed in a typical recording)
- Data encoding (8-bit unsigned, 16-bit LE signed)
- Physical calibration from the `.exg` configuration
- Event sub-file formats (micro-arousals, leg movements, hypnogram)

## Limitations

- Tested with a single Hypnea 20 recording (software version 2013014). Other Cidelec devices or firmware versions may produce slightly different files.
- Physical calibration (Vcc values) is read from the `.exg` sub-file but has not been validated against the Cidelec software. Amplitude scaling should be approximately correct.
- The EDF output does not use EDF+ annotations. Micro-arousals and leg movements are encoded as binary signal channels rather than timestamped annotation events.
- Body position codes are approximate (0=unknown, 1=left, 2=right, 3=supine, 4=prone) and may vary with sensor configuration.

## License

GPLv3
