"""Shared literal whole-word matching for searchable Chronify text."""

import re


def contains_literal_word(text, spelling):
    """Return whether spelling occurs literally between Unicode word boundaries."""
    if not spelling:
        return False

    pattern = rf"(?<!\w){re.escape(spelling)}(?!\w)"
    return re.search(pattern, text) is not None
