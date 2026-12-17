# Set builder suggestions are rule-based

- Date: 2026-12-17
- Confidence: stated
- Decision: next-track suggestions in the set builder come from fixed mixing rules (Camelot same / ±1 / relative / +2, tempo within a tolerance with half/double time, same genre folder bonus), computed by the api on request. No learned model, no automatic set generation.
- Why: Max approved set building for V2 (MASTER_SPEC rev 2) while ML recommendation and automatic set generation stay excluded. Fixed rules are explainable: every suggestion shows the key relation and tempo change.
- Consequences: suggestions only look at the previous track; energy and mood are not modelled. Changing the weights is a code change in `shared/library/harmonic.py` with tests.
- Related: [[MASTER_SPEC]] rev 2, [[ARCHITECTURE]] rev 4, [[DATABASE_SCHEMA]] rev 6.
