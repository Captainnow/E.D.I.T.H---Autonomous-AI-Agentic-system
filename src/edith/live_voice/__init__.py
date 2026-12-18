"""EDITH's live voice: natural turn-taking for the always-on desktop voice.

    STANDBY -> LISTENING -> PROCESSING_OR_EXECUTING -> SPEAKING -> (follow-up) LISTENING

Pieces, each small and testable on its own:

- ``endpointing``: when a pause means "done" (~450 ms) or "still thinking" (up to 1.35 s).
- ``text``: markdown stripping and sentence streaming into the voice.
- ``standby``: the 15 s genuine-silence gate before EDITH goes quiet.
- ``turn``: the state machine that ties them together.
- ``vad``: speech onset (Silero when its model is present, energy otherwise) and the echo gate.
- ``player``: one voice at a time, hard-flushed in under 50 ms on barge-in.
- ``tts_client`` / ``voice_server``: the cloned voice (Chatterbox / F5) in its own process.
"""
