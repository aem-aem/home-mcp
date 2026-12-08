"""Light module (no Strands import) so the command line can report problems without it."""


class ChatError(Exception):
    """A problem to show to the user as is. Messages never contain secrets."""
