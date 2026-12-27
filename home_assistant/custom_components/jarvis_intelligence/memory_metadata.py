"""Normalise common personal memory subjects."""

import re


_FAVOURITE = re.compile(
    r"^my favou?rite\s+"
    r"(?P<subject>[a-z][a-z -]{0,60}?)"
    r"\s+(?:is|are)\s+.+$",
    re.IGNORECASE,
)


def normalise_memory_metadata(category, subject, content):
    category = category.strip().casefold()
    subject = " ".join(subject.split())

    if __package__:
        from .memory_candidates import extract_memory_candidate
    else:
        from memory_candidates import extract_memory_candidate

    candidate = extract_memory_candidate(content)

    if candidate is not None:
        category = candidate["category"]
        subject = candidate["subject"]
    else:
        match = _FAVOURITE.fullmatch(content.strip())

        if match:
            category = "preference"
            topic = match.group("subject").strip().lower()
            subject = f"Favourite {topic}"

    if category not in {
        "personal",
        "preference",
        "home",
        "project",
        "general",
    }:
        raise ValueError("Invalid memory category")

    if not subject or len(subject) > 150:
        raise ValueError("Invalid memory subject")

    if any(ord(character) < 32 for character in subject):
        raise ValueError("Invalid memory subject")

    return category, subject
