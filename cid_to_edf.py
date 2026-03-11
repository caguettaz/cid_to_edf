#!/usr/bin/env python3
"""
Convert Cidelec Hypnea .cid files to EDF (European Data Format).

The .cid format is a proprietary container from Cidelec (used by the Hypnea 2
PSG device). It stores multiple sub-files (channels, results, config) in a
flat archive. Each sub-file is prefixed by a "idcid" marker followed by the
filename and metadata.

File structure:
  - Magic: "CIDELEC01" at offset 0
  - Sub-entries, each starting with: idcid\x00\x00\x00\x00\x00<filename>\x00...<header>...
  - In each header, the pattern \xcd\xca\x00\x00 is followed by a 4-byte
    big-endian data size, then immediately the raw sample data.
  - 8-bit channels: unsigned byte samples (0-255), centered at 128 for AC signals
  - 16-bit channels: little-endian signed int16 samples
  - The ".exg" sub-file contains channel configuration (names, types, Vcc, etc.)
  - The ".dat" sub-file contains recording metadata (date, duration, etc.)

Channel naming convention (sample rates are deduced from file_size / duration):
  EE1-EE6 / EE*_16b_125Hz  -> EEG (F4-A1, C4-A1, O2-A1, F3-A2, C3-A2, O1-A2)
  OO1-OO3 / OO*_16b_125Hz  -> EOG (OG-A1, OD-A1) + ECG
  EM1-EM3 / EM*_16b_250Hz  -> EMG (Menton1, Menton2, Jmb3)
  EC1-EC6                   -> EEG (8-bit, derived)
  ABD, THO                  -> Abdominal/Thoracic effort
  SPR                       -> Snoring/Sound
  SAT                       -> SpO2
  FCA                       -> Heart rate
  SO1, SO2                  -> SpO2 waveform / plethysmogram
  NAS16_128                 -> Nasal pressure (16-bit)
  POS                       -> Body position (upsampled to 1 Hz)
  ELP                       -> Nasal pressure/flow
  DFI                       -> Flow limitation index (derived)
  LIM                       -> Flow limitation events (text, EEG sample units)
"""

import struct
import sys
import os
import datetime
import argparse
import numpy as np


def find_subfiles(data):
    """Find all idcid sub-file entries in the .cid data."""
    entries = []
    pos = 0
    while True:
        idx = data.find(b'idcid\x00\x00\x00\x00\x00', pos)
        if idx == -1:
            break
        name_start = idx + 10
        name_end = data.find(b'\x00', name_start)
        name = data[name_start:name_end].decode('ascii', errors='replace')
        entries.append((idx, name, name_end))
        pos = idx + 1
    return entries


def extract_subfile_data(data, entry_offset, name_end):
    """Extract raw sample data from a sub-file entry.

    The entry header is always 55 bytes from the idcid marker:
      +0:  "idcid\x00\x00\x00\x00\x00" (10 bytes)
      +10: null-terminated filename + padding
      +47: entry type magic (4 bytes)
      +51: data size (4 bytes, big-endian uint32)
      +55: data payload

    Returns (data_bytes, data_size) or (None, 0) if not found.
    """
    size = struct.unpack('>I', data[entry_offset + 51:entry_offset + 55])[0]
    if size == 0:
        return None, 0
    data_start = entry_offset + 55
    return data[data_start:data_start + size], size


def parse_exg(data, entries, base_name):
    """Parse the .exg configuration to get channel details."""
    channels = {}
    for idx, name, name_end in entries:
        if name.lower().endswith('.exg'):
            raw, size = extract_subfile_data(data, idx, name_end)
            if raw is None:
                continue
            text = raw.decode('ascii', errors='replace')
            for line in text.split('\n'):
                line = line.strip().strip('\r')
                if line.startswith('-voie'):
                    # Parse: -voie1:O/Nom=F4-A1/type=EEG/...
                    colon = line.index(':')
                    voie_num = int(line[5:colon])
                    params = {}
                    for part in line[colon + 1:].split('/'):
                        if '=' in part:
                            k, v = part.split('=', 1)
                            params[k] = v
                        elif part:
                            params[part] = True
                    channels[voie_num] = params
            break
    return channels


def parse_dat_header(data, entries):
    """Parse recording metadata from the .dat sub-file and main header."""
    info = {}
    # Parse the text header at the beginning of the file
    header_text = data[:0x7000].decode('ascii', errors='replace')
    for line in header_text.replace('\r\n', '\n').split('\n'):
        line = line.strip()
        if line.startswith('-') and ':' in line:
            key, _, val = line[1:].partition(':')
            info[key] = val
    return info


def parse_events(data, entry_lookup, ext, duration_sec):
    """Parse a text-based event sub-file (MEV, MPJ, etc.).

    Each line: start_sample  duration_samples  type [...]
    The sample clock rate is auto-deduced by finding the standard rate that
    makes the last event fall within the recording duration.

    Returns (events, deduced_fs) where events is a list of
    (start_sec, duration_sec, event_type) tuples.
    """
    if ext not in entry_lookup and ext.upper() not in entry_lookup:
        return [], None
    key = ext if ext in entry_lookup else ext.upper()
    e_idx, e_name, e_name_end = entry_lookup[key]
    raw, size = extract_subfile_data(data, e_idx, e_name_end)
    if raw is None:
        return [], None
    text = raw.decode('ascii', errors='replace')

    # First pass: collect raw sample values
    raw_events = []
    for line in text.strip().split('\n'):
        parts = line.split()
        if len(parts) >= 3:
            try:
                start_sample = int(parts[0])
                dur_sample = int(parts[1])
                etype = int(parts[2])
                if start_sample >= 0:
                    raw_events.append((start_sample, dur_sample, etype))
            except ValueError:
                continue

    if not raw_events:
        return [], None

    # Deduce the sample rate: find the standard rate where the last event
    # (start + duration) fits within the recording but is closest to the end.
    max_sample = max(s + d for s, d, _ in raw_events)
    best_rate = None
    best_end = 0
    for rate in STANDARD_RATES:
        end_sec = max_sample / rate
        if end_sec <= duration_sec and end_sec > best_end:
            best_end = end_sec
            best_rate = rate

    if best_rate is None:
        # All rates overshoot; pick the one closest to duration
        best_rate = min(STANDARD_RATES, key=lambda r: abs(max_sample / r - duration_sec))

    events = [(s / best_rate, d / best_rate, t) for s, d, t in raw_events]
    return events, best_rate


def parse_hypnogram(data, entry_lookup):
    """Parse the STD (sleep staging) sub-file.

    Returns list of (epoch_index, stage_code) or empty list.
    Stage codes: 0=not scored, 2=N3, 3=N2, 4=N1, 5=REM, 6=Wake.
    """
    for ext in ['STD', 'std']:
        if ext in entry_lookup:
            e_idx, e_name, e_name_end = entry_lookup[ext]
            raw, size = extract_subfile_data(data, e_idx, e_name_end)
            if raw is None:
                continue
            text = raw.decode('ascii', errors='replace')
            lines = [l.strip() for l in text.strip().split('\n') if l.strip()]
            if len(lines) < 2:
                continue
            # First line is a header (e.g. "1282"), rest are stage values
            stages = []
            for l in lines[1:]:
                try:
                    stages.append(int(l))
                except ValueError:
                    continue
            return stages
    return []


def events_to_signal(events, duration_sec, sample_rate=1):
    """Convert event list to a binary signal (0/1) at given sample rate.

    events: list of (start_sec, duration_sec, type)
    Returns numpy int16 array of length duration_sec * sample_rate.
    """
    total_samples = duration_sec * sample_rate
    signal = np.zeros(total_samples, dtype=np.int16)
    for start, dur, etype in events:
        s = int(start * sample_rate)
        e = int((start + dur) * sample_rate)
        s = max(0, min(s, total_samples))
        e = max(0, min(e, total_samples))
        signal[s:e] = 1
    return signal


def hypnogram_to_signal(stages, duration_sec, sample_rate=1):
    """Convert hypnogram stage list to a continuous signal.

    Maps Cidelec codes to AASM-conventional values for display:
      6 -> 0 (Wake)
      5 -> -1 (REM)
      4 -> -2 (N1)
      3 -> -3 (N2)
      2 -> -4 (N3)
      0,1 -> 1 (not scored / movement)

    Returns numpy int16 array at sample_rate Hz.
    """
    stage_map = {0: 1, 1: 1, 2: -4, 3: -3, 4: -2, 5: -1, 6: 0}
    total_samples = duration_sec * sample_rate
    signal = np.zeros(total_samples, dtype=np.int16)

    if not stages:
        return signal

    epoch_dur = 30  # Standard AASM 30-second epochs
    for i, stage in enumerate(stages):
        mapped = stage_map.get(stage, 1)
        s = int(i * epoch_dur * sample_rate)
        e = int((i + 1) * epoch_dur * sample_rate)
        s = max(0, min(s, total_samples))
        e = max(0, min(e, total_samples))
        signal[s:e] = mapped

    return signal


STANDARD_RATES = [1, 2, 4, 8, 16, 32, 64, 128, 256, 512]


def deduce_sample_rate(file_size, duration_sec, bytes_per_sample=1):
    """Deduce sample rate from file size and recording duration.

    Computes file_size / duration / bytes_per_sample and snaps to the nearest
    standard power-of-2 rate (within 10% tolerance).
    Returns the snapped rate, or the raw rounded rate if no standard matches.
    """
    if duration_sec <= 0 or file_size <= 0:
        return None
    raw_rate = file_size / bytes_per_sample / duration_sec
    for std in STANDARD_RATES:
        if abs(raw_rate - std) <= std * 0.1:
            return std
    return round(raw_rate)


def write_edf(filename, signals, patient_info, recording_info, start_datetime,
              duration_sec, data_record_duration=1):
    """Write an EDF file.

    signals: list of dicts with keys:
        label, transducer_type, physical_dimension, physical_min, physical_max,
        digital_min, digital_max, prefiltering, samples_per_record, data (numpy int16 array)
    """
    ns = len(signals)
    num_records = int(duration_sec / data_record_duration)

    with open(filename, 'wb') as f:
        # --- HEADER ---
        header_bytes = 256 + ns * 256

        def write_field(val, length):
            s = str(val)[:length].ljust(length)
            f.write(s.encode('ascii'))

        # Fixed header (256 bytes)
        write_field('0', 8)  # version
        write_field(patient_info, 80)  # patient
        write_field(recording_info, 80)  # recording
        write_field(start_datetime.strftime('%d.%m.%y'), 8)  # start date
        write_field(start_datetime.strftime('%H.%M.%S'), 8)  # start time
        write_field(header_bytes, 8)  # header bytes
        write_field('', 44)  # reserved (EDF)
        write_field(num_records, 8)  # number of data records
        write_field(data_record_duration, 8)  # duration of each record in seconds
        write_field(ns, 4)  # number of signals

        # Signal headers (ns * 256 bytes total, written field-by-field for all signals)
        for sig in signals:
            write_field(sig['label'], 16)
        for sig in signals:
            write_field(sig.get('transducer_type', ''), 80)
        for sig in signals:
            write_field(sig['physical_dimension'], 8)
        for sig in signals:
            write_field(sig['physical_min'], 8)
        for sig in signals:
            write_field(sig['physical_max'], 8)
        for sig in signals:
            write_field(sig['digital_min'], 8)
        for sig in signals:
            write_field(sig['digital_max'], 8)
        for sig in signals:
            write_field(sig.get('prefiltering', ''), 80)
        for sig in signals:
            write_field(sig['samples_per_record'], 8)
        for sig in signals:
            write_field('', 32)  # reserved

        assert f.tell() == header_bytes, f"Header size mismatch: {f.tell()} != {header_bytes}"

        # --- DATA RECORDS ---
        for rec in range(num_records):
            for sig in signals:
                spr = sig['samples_per_record']
                start_sample = rec * spr
                end_sample = start_sample + spr
                samples = sig['data'][start_sample:end_sample]
                # Pad with zeros if we don't have enough data
                if len(samples) < spr:
                    samples = np.pad(samples, (0, spr - len(samples)),
                                     mode='constant', constant_values=0)
                f.write(samples.astype('<i2').tobytes())


def convert_cid_to_edf(cid_path, edf_path=None, use_16bit=True):
    """Convert a .cid file to .edf format.

    Args:
        cid_path: Path to the input .cid file
        edf_path: Path for the output .edf file (default: same name with .edf extension)
        use_16bit: If True, prefer _16b_ channels for EEG/EMG (higher resolution)
    """
    if edf_path is None:
        edf_path = os.path.splitext(cid_path)[0] + '.edf'

    print(f"Reading {cid_path}...")
    with open(cid_path, 'rb') as f:
        data = f.read()

    # Verify magic
    if not data.startswith(b'CIDELEC'):
        print("ERROR: Not a valid CIDELEC file!")
        sys.exit(1)

    print(f"File size: {len(data):,} bytes")

    # Find all sub-files
    entries = find_subfiles(data)
    print(f"Found {len(entries)} sub-file entries")

    # Build lookup by extension/name (case-insensitive keys for robustness,
    # since some entries use e.g. "ague03066UEU.MEV" vs "ague03066ueu.ABD")
    entry_lookup = {}
    base_name = None
    for idx, name, name_end in entries:
        if '.' in name:
            bname, ext = name.rsplit('.', 1)
            if base_name is None:
                base_name = bname
            # Store with original-case key; also store a case-insensitive fallback
            entry_lookup[ext] = (idx, name, name_end)
            entry_lookup[ext.upper()] = (idx, name, name_end)
        else:
            entry_lookup[name] = (idx, name, name_end)

    # Parse metadata
    info = parse_dat_header(data, entries)
    exg_channels = parse_exg(data, entries, base_name)

    print(f"\nRecording info:")
    print(f"  Device: {info.get('MaterielUtilise', 'Unknown')}")
    print(f"  Type: {info.get('Type_enregistrement', 'Unknown')}")
    print(f"  Date: {info.get('DateEnregistrement', 'Unknown')}")
    print(f"  EEG frequency: {info.get('FrequenceEEG125', 'Unknown')} Hz")
    if exg_channels:
        print(f"  EXG channels:")
        for num, params in sorted(exg_channels.items()):
            print(f"    voie{num}: {params.get('Nom', '?')} ({params.get('type', '?')})"
                  f" Vcc={params.get('Vcc', '?')}uV fs={params.get('fs', params.get('FS', '?'))}Hz")

    # Parse start date/time
    date_str = info.get('DateEnregistrement', '')
    if date_str:
        parts = date_str.split('/')
        if len(parts) >= 5:
            day, month, year = int(parts[0]), int(parts[1]), int(parts[2])
            hour, minute = int(parts[3]), int(parts[4])
            start_dt = datetime.datetime(year, month, day, hour, minute, 0)
        else:
            start_dt = datetime.datetime(2026, 1, 1, 0, 0, 0)
    else:
        start_dt = datetime.datetime(2026, 1, 1, 0, 0, 0)

    duration_h = int(info.get('DUREE_HEURE', info.get('duree_acquisition', '8')))
    duration_m = int(info.get('DUREE_MINUTE', '0'))
    duration_sec = duration_h * 3600 + duration_m * 60
    print(f"  Duration: {duration_h}h{duration_m:02d}m ({duration_sec} seconds)")
    print(f"  Start: {start_dt}")

    # Define which channels to export to EDF
    # Map: (subfile_ext, is_16bit, label, unit, phys_min, phys_max, transducer)
    # Sample rates are deduced from file size / duration / bytes_per_sample.
    eeg_vcc = 120  # uV from exg config
    eog_vcc = 200
    ecg_vcc = 1000
    emg_vcc = 20

    channel_defs = []

    if use_16bit:
        eeg_names = ['F4-A1', 'C4-A1', 'O2-A1', 'F3-A2', 'C3-A2', 'O1-A2']
        for i, label in enumerate(eeg_names, 1):
            ext = f'EE{i}_16b_125Hz'
            if ext in entry_lookup:
                channel_defs.append((ext, True, f'EEG {label}', 'uV',
                                     -eeg_vcc, eeg_vcc, 'EEG electrode'))

        eog_names = ['EOG OG-A1', 'EOG OD-A1']
        for i, label in enumerate(eog_names, 1):
            ext = f'OO{i}_16b_125Hz'
            if ext in entry_lookup:
                channel_defs.append((ext, True, label, 'uV',
                                     -eog_vcc, eog_vcc, 'EOG electrode'))

        if 'OO3' in entry_lookup:
            channel_defs.append(('OO3', False, 'ECG', 'uV',
                                 -ecg_vcc, ecg_vcc, 'ECG electrode'))

        emg_names = ['EMG Menton1', 'EMG Menton2', 'EMG Jmb3']
        for i, label in enumerate(emg_names, 1):
            ext = f'EM{i}_16b_250Hz'
            if ext in entry_lookup:
                channel_defs.append((ext, True, label, 'uV',
                                     -emg_vcc, emg_vcc, 'EMG electrode'))
    else:
        eeg_names = ['F4-A1', 'C4-A1', 'O2-A1', 'F3-A2', 'C3-A2', 'O1-A2']
        for i, label in enumerate(eeg_names, 1):
            ext = f'EE{i}'
            if ext in entry_lookup:
                channel_defs.append((ext, False, f'EEG {label}', 'uV',
                                     -eeg_vcc, eeg_vcc, 'EEG electrode'))

        eog_names = ['EOG OG-A1', 'EOG OD-A1']
        for i, label in enumerate(eog_names, 1):
            ext = f'OO{i}'
            if ext in entry_lookup:
                channel_defs.append((ext, False, label, 'uV',
                                     -eog_vcc, eog_vcc, 'EOG electrode'))

        if 'OO3' in entry_lookup:
            channel_defs.append(('OO3', False, 'ECG', 'uV',
                                 -ecg_vcc, ecg_vcc, 'ECG electrode'))

        emg_names = ['EMG Menton1', 'EMG Menton2', 'EMG Jmb3']
        for i, label in enumerate(emg_names, 1):
            ext = f'EM{i}'
            if ext in entry_lookup:
                channel_defs.append((ext, False, label, 'uV',
                                     -emg_vcc, emg_vcc, 'EMG electrode'))

    # Nasal pressure (16-bit)
    if 'NAS16_128' in entry_lookup:
        channel_defs.append(('NAS16_128', True, 'Nasal Pres', 'cmH2O',
                             -10, 10, 'Nasal cannula'))

    # Respiratory effort
    if 'THO' in entry_lookup:
        channel_defs.append(('THO', False, 'Thor effort', '', -1, 1, 'Thoracic belt'))
    if 'ABD' in entry_lookup:
        channel_defs.append(('ABD', False, 'Abdo effort', '', -1, 1, 'Abdominal belt'))

    # Snoring
    if 'SPR' in entry_lookup:
        channel_defs.append(('SPR', False, 'Snoring', '', 0, 1, 'Microphone'))

    # SpO2 waveform
    if 'SO1' in entry_lookup:
        channel_defs.append(('SO1', False, 'SpO2 wave', '', 0, 100, 'Pulse oximeter'))

    # SpO2
    if 'SAT' in entry_lookup:
        channel_defs.append(('SAT', False, 'SpO2', '%', 0, 100, 'Pulse oximeter'))

    # Heart rate
    if 'FCA' in entry_lookup:
        channel_defs.append(('FCA', False, 'Heart Rate', 'bpm', 0, 255, 'Pulse oximeter'))

    # Body position (1 sample per 60 seconds, upsampled to 1 Hz for EDF)
    if 'POS' in entry_lookup:
        channel_defs.append(('POS', False, 'Position', '', 0, 7, 'Position sensor'))

    # Flow (nasal thermistor)
    if 'ELP' in entry_lookup:
        channel_defs.append(('ELP', False, 'Flow', '', -1, 1, 'Nasal thermistor'))

    # Flow limitation index (derived flattening index)
    if 'DFI' in entry_lookup:
        channel_defs.append(('DFI', False, 'Flow Limit Idx', '',
                             -1, 1, 'Derived'))

    # Parse events (sample rate auto-deduced per event file) and hypnogram
    mev_events, mev_fs = parse_events(data, entry_lookup, 'MEV', duration_sec)
    mpj_events, mpj_fs = parse_events(data, entry_lookup, 'MPJ', duration_sec)
    lim_events, lim_fs = parse_events(data, entry_lookup, 'LIM', duration_sec)
    hypnogram = parse_hypnogram(data, entry_lookup)

    if mev_events:
        print(f"  Micro-arousals (MEV): {len(mev_events)} events (deduced fs={mev_fs} Hz)")
    if mpj_events:
        print(f"  Leg movements (MPJ): {len(mpj_events)} events (deduced fs={mpj_fs} Hz)")
    if lim_events:
        print(f"  Flow limitations (LIM): {len(lim_events)} events (deduced fs={lim_fs} Hz)")
    if hypnogram:
        print(f"  Hypnogram (STD): {len(hypnogram)} epochs")

    print(f"\nExporting {len(channel_defs)} signal channels + event channels to EDF...")

    # Extract channel data and build EDF signal list
    data_record_duration = 1  # 1-second records
    signals = []

    for ext, is_16bit, label, unit, phys_min, phys_max, transducer in channel_defs:
        if ext not in entry_lookup:
            print(f"  WARNING: Channel {ext} not found, skipping")
            continue

        e_idx, e_name, e_name_end = entry_lookup[ext]
        raw, size = extract_subfile_data(data, e_idx, e_name_end)

        if raw is None or size == 0:
            print(f"  WARNING: No data for {ext}, skipping")
            continue

        bytes_per_sample = 2 if is_16bit else 1

        # Deduce sample rate from file size
        deduced_rate = deduce_sample_rate(size, duration_sec, bytes_per_sample)
        if deduced_rate is None:
            print(f"  WARNING: Cannot deduce rate for {ext}, skipping")
            continue

        # Handle position channel specially (very low rate -> upsample to 1 Hz)
        if label == 'Position':
            pos_samples = np.frombuffer(raw, dtype=np.uint8)
            # Compute seconds per sample (e.g. 60 for 1/60 Hz)
            n_samples = len(pos_samples)
            secs_per_sample = max(1, round(duration_sec / n_samples)) if n_samples > 0 else 60
            # Upsample to 1 Hz
            upsampled = np.repeat(pos_samples, secs_per_sample)
            target_len = duration_sec
            if len(upsampled) >= target_len:
                signal_data = upsampled[:target_len].astype(np.int16)
            else:
                signal_data = np.pad(upsampled, (0, target_len - len(upsampled)),
                                     mode='edge').astype(np.int16)
            actual_rate = 1
            digital_min = 0
            digital_max = 7
        elif is_16bit:
            signal_data = np.frombuffer(raw, dtype='<i2')
            actual_rate = deduced_rate
            digital_min = -32768
            digital_max = 32767
        else:
            raw_u8 = np.frombuffer(raw, dtype=np.uint8)
            # DC signals: keep 0-255 range; AC signals: center at 0
            if label.startswith(('SpO2', 'Heart', 'Snor')):
                signal_data = raw_u8.astype(np.int16)
                digital_min = 0
                digital_max = 255
            else:
                signal_data = raw_u8.astype(np.int16) - 128
                digital_min = -128
                digital_max = 127
            actual_rate = deduced_rate

        samples_per_record = actual_rate * data_record_duration
        expected_total = duration_sec * actual_rate

        print(f"  {label:16s}: {ext:20s} {actual_rate:4d} Hz, "
              f"{len(signal_data):>10,} samples "
              f"(expected {expected_total:>10,}), "
              f"range [{signal_data.min()}, {signal_data.max()}]")

        # Truncate or pad to exact expected length
        if len(signal_data) > expected_total:
            signal_data = signal_data[:expected_total]
        elif len(signal_data) < expected_total:
            signal_data = np.pad(signal_data, (0, expected_total - len(signal_data)),
                                 mode='constant', constant_values=0)

        signals.append({
            'label': label,
            'transducer_type': transducer,
            'physical_dimension': unit,
            'physical_min': phys_min,
            'physical_max': phys_max,
            'digital_min': digital_min,
            'digital_max': digital_max,
            'prefiltering': '',
            'samples_per_record': samples_per_record,
            'data': signal_data,
        })

    # Add micro-arousal channel (binary 0/1 signal at 1 Hz)
    if mev_events:
        mev_signal = events_to_signal(mev_events, duration_sec, sample_rate=1)
        print(f"  {'Micro-arousal':16s}: {'MEV':20s}    1 Hz, "
              f"{len(mev_signal):>10,} samples, "
              f"{len(mev_events)} events")
        signals.append({
            'label': 'Micro-arousal',
            'transducer_type': 'Auto-scored',
            'physical_dimension': '',
            'physical_min': 0,
            'physical_max': 1,
            'digital_min': 0,
            'digital_max': 1,
            'prefiltering': '',
            'samples_per_record': 1,
            'data': mev_signal,
        })

    # Add leg movement channel (binary 0/1 signal at 1 Hz)
    if mpj_events:
        mpj_signal = events_to_signal(mpj_events, duration_sec, sample_rate=1)
        print(f"  {'Leg movement':16s}: {'MPJ':20s}    1 Hz, "
              f"{len(mpj_signal):>10,} samples, "
              f"{len(mpj_events)} events")
        signals.append({
            'label': 'Leg movement',
            'transducer_type': 'Auto-scored',
            'physical_dimension': '',
            'physical_min': 0,
            'physical_max': 1,
            'digital_min': 0,
            'digital_max': 1,
            'prefiltering': '',
            'samples_per_record': 1,
            'data': mpj_signal,
        })

    # Add flow limitation channel (binary 0/1 signal at 1 Hz)
    if lim_events:
        lim_signal = events_to_signal(lim_events, duration_sec, sample_rate=1)
        print(f"  {'Flow limit':16s}: {'LIM':20s}    1 Hz, "
              f"{len(lim_signal):>10,} samples, "
              f"{len(lim_events)} events")
        signals.append({
            'label': 'Flow limit',
            'transducer_type': 'Auto-scored',
            'physical_dimension': '',
            'physical_min': 0,
            'physical_max': 1,
            'digital_min': 0,
            'digital_max': 1,
            'prefiltering': '',
            'samples_per_record': 1,
            'data': lim_signal,
        })

    # Add hypnogram channel (W=0, REM=-1, N1=-2, N2=-3, N3=-4)
    if hypnogram:
        hypno_signal = hypnogram_to_signal(hypnogram, duration_sec, sample_rate=1)
        print(f"  {'Sleep stage':16s}: {'STD':20s}    1 Hz, "
              f"{len(hypno_signal):>10,} samples, "
              f"{len(hypnogram)} epochs")
        signals.append({
            'label': 'Sleep stage',
            'transducer_type': 'Auto-scored',
            'physical_dimension': '',
            'physical_min': -4,
            'physical_max': 1,
            'digital_min': -4,
            'digital_max': 1,
            'prefiltering': '',
            'samples_per_record': 1,
            'data': hypno_signal,
        })

    # Patient info (anonymized in the .cid file with base64)
    patient = info.get('fichier', 'X')
    recording = f"Startdate {start_dt.strftime('%d-%b-%Y')} {info.get('MaterielUtilise', '')} {info.get('Type_enregistrement', '')}"

    print(f"\nWriting {edf_path}...")
    write_edf(edf_path, signals, patient, recording, start_dt,
              duration_sec, data_record_duration)

    edf_size = os.path.getsize(edf_path)
    print(f"Done! EDF file size: {edf_size:,} bytes ({edf_size/1024/1024:.1f} MB)")
    print(f"  {len(signals)} channels, {duration_sec} seconds, "
          f"{duration_sec // data_record_duration} data records")


def main():
    parser = argparse.ArgumentParser(
        description='Convert Cidelec .cid files to EDF format')
    parser.add_argument('input', help='Input .cid file')
    parser.add_argument('-o', '--output', help='Output .edf file (default: same name)')
    parser.add_argument('--8bit', dest='use_8bit', action='store_true',
                        help='Use 8-bit channels instead of 16-bit for EEG/EMG')
    args = parser.parse_args()

    convert_cid_to_edf(args.input, args.output, use_16bit=not args.use_8bit)


if __name__ == '__main__':
    main()
