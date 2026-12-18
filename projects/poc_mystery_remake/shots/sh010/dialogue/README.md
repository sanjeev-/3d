# SH010 — Viktor dialogue (temporary voice pass)

The earlier dialogue animation, renders and video belonged to the retired Tripo Viktor and were removed. The timing and voice assets below remain for reuse with the current Viktor's ARKit face.

- `phoneme_transcription.md`: full ARPAbet transcription, with syllable stress.
- `phonemes.csv`: 81 phoneme events, with seconds and frame timing.
- `dialogue_timing.json`: word, phrase and phoneme schedule.
- `viktor_dialogue.wav`: temporary macOS Daniel voice, with casual sentence pauses and the hesitation after “So...”. This is a generic synthetic voice, not a voice clone.

Phrase timing follows the actual synthetic recording. Phoneme timing inside phrases is estimated from phoneme duration weights; it is not forced-aligned to a recorded actor. It is an editable first dialogue pass. Replace the temporary voice and retime the speech curves for a final performance.

`prepare_dialogue.py` documents the CMU-dictionary transcription and temp-track assembly. The local speech synthesis source is preserved as `synthesize.swift`.
