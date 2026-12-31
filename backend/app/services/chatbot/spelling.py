"""Finds the known word that a misspelled one stands for: "restaring" is "restarting"."""

import re
from difflib import get_close_matches

# Shorter words are too much alike: "pod" and "pid".
MIN_LETTERS = 4
SIMILAR = 0.8

_ENDING = re.compile(r"(?:ing|ed|er|es|e|s)$")


def _form(word: str) -> str:
    return _ENDING.sub("", word)


def _intended(word: str, known: frozenset[str]) -> str:
    if word in known or len(word) < MIN_LETTERS or not word.isalpha():
        return word
    # The first letter is rarely wrong, only swapped. "builds" is no misspelled "build".
    similar = [
        other
        for other in known
        if len(other) >= MIN_LETTERS
        and other[0] in word[:2]
        and _form(other) != _form(word)
    ]
    letters = sorted(word)
    swapped = [other for other in similar if sorted(other) == letters]
    return next(iter(swapped or get_close_matches(word, similar, 1, SIMILAR)), word)


def _join(words: list[str], known: frozenset[str]) -> list[str]:
    """ "git hub" is one word, unless both parts are words that are known."""
    joined: list[str] = []
    for word in words:
        whole = joined[-1] + word if joined else ""
        if whole in known and not {joined[-1], word} <= known:
            joined[-1] = whole
        else:
            joined.append(word)
    return joined


def correct(words: list[str], known: frozenset[str]) -> list[str]:
    return [_intended(word, known) for word in _join(words, known)]
