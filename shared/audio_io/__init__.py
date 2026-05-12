"""Shared audio I/O adapters and fixture synthesis.

Promoted in Chain 9 from `services/validation-worker/app/audio_io.py` so the
metadata-worker, fingerprint-worker, and validation-worker can all consume
the same `AudioReader` + `Fingerprinter` adapters without cross-service
imports.

Public API:

    MutagenSoundfileReader     — production AudioReader (mutagen + soundfile)
    FpcalcFingerprinter        — production Fingerprinter (shells out to fpcalc)
    generate_fixtures(dest)    — synthesize the canonical audio test corpus
    FixtureSet                 — paths produced by generate_fixtures
    make_click_track(bpm, ...) — known-BPM click track for metadata-worker tests
    SAMPLE_RATE                — fixture sample rate constant (44_100)

The Protocols `AudioReader` and `Fingerprinter` continue to live in
`shared.validation.models` — they're the validation library's contract and
this module is the production wiring for them. Importing from
`shared.audio_io` always satisfies both contracts:

    from shared.audio_io import MutagenSoundfileReader, FpcalcFingerprinter
    from shared.validation import AudioReader, Fingerprinter   # type only

`libsndfile-only` limitation carries over: `MutagenSoundfileReader.load_samples`
works for FLAC/WAV but not MP3/AAC (libsndfile has no decoders for those).
metadata-worker uses librosa's audioread/ffmpeg path for MP3 — see its own
loader. The fingerprint-worker doesn't need samples (fpcalc decodes the file
itself), so MP3 fingerprinting works through `FpcalcFingerprinter`.
"""
from shared.audio_io.fixtures import (
    FixtureSet,
    SAMPLE_RATE,
    generate_fixtures,
    make_click_track,
)
from shared.audio_io.readers import (
    FpcalcFingerprinter,
    MutagenSoundfileReader,
)

__all__ = [
    "FixtureSet",
    "FpcalcFingerprinter",
    "MutagenSoundfileReader",
    "SAMPLE_RATE",
    "generate_fixtures",
    "make_click_track",
]
