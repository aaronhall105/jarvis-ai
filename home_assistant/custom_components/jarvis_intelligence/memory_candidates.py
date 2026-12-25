"""Conservative recognition of useful personal memory candidates."""

import re


_RULES = (
    (
        "preference",
        re.compile(
            r"^my favou?rite (?P<topic>[a-z][a-z -]{0,60}?)"
            r" (?:is|are) .+$",
            re.IGNORECASE,
        ),
        "Favourite {topic}",
    ),
    (
        "personal",
        re.compile(
            r"^i (?:now )?work (?:for|at) .+$",
            re.IGNORECASE,
        ),
        "Employment",
    ),
    (
        "personal",
        re.compile(
            r"^i (?:now )?work as .+$",
            re.IGNORECASE,
        ),
        "Occupation",
    ),
    (
        "project",
        re.compile(
            r"^my project is called .+$",
            re.IGNORECASE,
        ),
        "Project name",
    ),
    (
        "personal",
        re.compile(
            r"^i usually (?:wake up|go to bed|start work|finish work)"
            r" at .+$",
            re.IGNORECASE,
        ),
        "Daily routine",
    ),
)


def extract_memory_candidate(user_text):
    """Return a candidate from the original user's words."""

    if not isinstance(user_text, str):
        return None

    text = user_text.strip()

    if not text or len(text) > 500:
        return None

    if any(ord(character) < 32 for character in text):
        return None

    if "?" in text:
        return None

    # Avoid automatically suggesting obvious credentials.
    if re.search(
        r"\b(?:password|passcode|pin|secret|"
        r"api key|access token|private key|"
        r"bank account|credit card)\b",
        text,
        re.IGNORECASE,
    ):
        return None

    for category, pattern, subject in _RULES:
        match = pattern.fullmatch(text)

        if match is None:
            continue

        groups = match.groupdict()

        if "topic" in groups:
            subject = subject.format(
                topic=groups["topic"].strip().lower()
            )

        if subject == "Daily routine":
            subject = next(
                (
                    phrase.capitalize()
                    for phrase in (
                        "wake up",
                        "go to bed",
                        "start work",
                        "finish work",
                    )
                    if text.casefold().startswith(
                        "i usually " + phrase + " at "
                    )
                ),
                subject,
            )

        return {
            "category": category,
            "subject": subject,
            "content": text,
        }

    return None
