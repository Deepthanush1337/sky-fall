"""Skyfall: open-source, model-agnostic voice-and-screen computer-use agent for macOS, Windows and Linux."""

__version__ = "0.3.0"

# Like the native clients, report only major.minor on the wire.
RELEASE_SERIES = ".".join(__version__.split(".")[:2])
