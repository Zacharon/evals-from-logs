"""Errors the CLI turns into a readable message and a non-zero exit."""


class EvalsError(Exception):
    """Base class for expected, user-facing failures."""


class InputError(EvalsError):
    """A log file or suite file is missing or malformed."""


class ModelError(EvalsError):
    """A model could not be configured or reached."""

    attempts = 1  # how many times the request was sent before giving up


class TransientModelError(ModelError):
    """A model request failed in a way that may pass: worth asking again."""
