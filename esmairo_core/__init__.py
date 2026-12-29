"""ESMAIRO Assistant — core package.

Offline-first, owner-only voice assistant core. The package is organised as a
set of independent, composable engines that together implement the ESMAIRO
assistant:

    Wake Word Engine      -> detects the keyword "اسمایرو"
    Speaker Verification  -> confirms the speaker is the enrolled owner
    Anti-Spoofing Engine  -> rejects replayed / synthetic audio (liveness)
    Speech Recognition    -> Persian ASR (offline, lightweight)
    Persian NLU Engine    -> intent + entity understanding
    Task Execution Engine -> multi-step autonomous planning
    ... and the rest of the specified module set.

The single most important architectural guarantee lives in
``esmairo_core.core.assistant``: an incoming audio stream is NEVER activated
unless it passes wake-word detection AND owner speaker verification AND
liveness checks. There is no public / fallback mode that lets an anonymous
voice activate the assistant.
"""

__version__ = "0.1.0"
__product__ = "ESMAIRO"

# The single activation phrase. It is hard-coded and central to the security
# model: the assistant activates only when THIS phrase is heard, spoken by the
# enrolled owner, and confirmed alive (not a replay).
WAKE_PHRASE = "اسمایرو"

# The assistant's canonical acknowledgement once the owner is verified.
OWNER_ACKNOWLEDGEMENT = "بله قربان؟"

# Lazy re-exports keep individual engines lightweight to import and avoid
# circular initialization when storage/speaker modules are embedded separately.
__all__ = [
    "__version__", "WAKE_PHRASE", "OWNER_ACKNOWLEDGEMENT",
    "AssistantCore", "ActivationResult", "VoiceSession",
    "EnrollmentService", "EnrollmentResult", "EsmairoRuntime",
]


def __getattr__(name: str):
    if name in {"AssistantCore", "ActivationResult", "VoiceSession"}:
        from . import core
        value = getattr(core, name)
    elif name in {"EnrollmentService", "EnrollmentResult"}:
        from . import enrollment
        value = getattr(enrollment, name)
    elif name == "EsmairoRuntime":
        from . import runtime
        value = runtime.EsmairoRuntime
    else:
        raise AttributeError(name)
    globals()[name] = value
    return value
