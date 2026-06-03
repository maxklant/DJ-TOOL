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
from shared.audio_io.readers import (
    FpcalcFingerprinter,
    MutagenSoundfileReader,
)

# Fixtures are lazy-imported: they pull in `soundfile` (libsndfile bindings),
# which is a test-only dependency. fingerprint-worker / metadata-worker /
# validation-worker need the production readers above, but only the test
# conftests need the fixture generators. Importing them eagerly forced every
# worker image to ship soundfile or crash at boot.
_LAZY_FIXTURE_NAMES = {"FixtureSet", "SAMPLE_RATE", "generate_fixtures", "make_click_track"}


def __getattr__(name: str):
    if name in _LAZY_FIXTURE_NAMES:
        from shared.audio_io import fixtures as _fixtures
        return getattr(_fixtures, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "FixtureSet",
    "FpcalcFingerprinter",
    "MutagenSoundfileReader",
    "SAMPLE_RATE",
    "generate_fixtures",
    "make_click_track",
]
