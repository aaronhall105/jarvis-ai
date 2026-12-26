"""Conservative recognition of stable personal memory candidates."""

import re


_TOPIC_ALIASES = {
    "color": "colour",
    "colors": "colour",
    "colours": "colour",
    "foods": "food",
    "drinks": "drink",
    "movies": "film",
    "movie": "film",
    "films": "film",
    "sports": "sport",
    "songs": "song",
}

_ALLOWED_TOPICS = {
    "colour",
    "food",
    "drink",
    "film",
    "sport",
    "song",
    "music",
    "book",
    "animal",
    "season",
    "game",
    "fruit",
    "vegetable",
    "cuisine",
    "restaurant",
    "hobby",
    "artist",
    "band",
}

_TOPIC = r"(?P<topic>[a-z][a-z -]{0,60}?)"

_RULES = (
    (
        "preference",
        rf"my favou?rite {_TOPIC} (?:is|are) .+",
        "Favourite {topic}",
    ),
    (
        "preference",
        rf".+ (?:is|are) my favou?rite {_TOPIC}",
        "Favourite {topic}",
    ),
    (
        "personal",
        r"i (?:now )?work (?:for|at) .+",
        "Employment",
    ),
    (
        "personal",
        r"i(?: am|'m|’m) employed by .+",
        "Employment",
    ),
    (
        "personal",
        r"i (?:now )?work as .+",
        "Occupation",
    ),
    (
        "project",
        r"my project is (?:called|named) .+",
        "Project name",
    ),
    (
        "personal",
        r"i (?:usually|normally|typically) "
        r"(?P<routine>wake up|go to bed|start work|finish work)"
        r" at .+",
        "{routine}",
    ),
)

_BLOCKED = re.compile(
    r"\b(?:password|passcode|pin|secret|"
    r"api key|access token|private key|"
    r"bank account|credit card|"
    r"diagnosis|diagnosed|medication|"
    r"religion|political party|"
    r"sexual orientation|criminal record|"
    r"today|tomorrow|temporarily|"
    r"this week|this month|for now|"
    r"might|maybe|perhaps|"
    r"not|never|pretend|imagine|"
    r"and|but|because)\b",
    re.IGNORECASE,
)


def extract_memory_candidate(user_text):
    """Recognise stable facts without authorising a memory write."""

    if not isinstance(user_text, str):
        return None

    text = user_text.strip()

    if not text or len(text) > 500:
        return None

    if any(ord(character) < 32 for character in text):
        return None

    if any(character in text for character in '?;:"“”'):
        return None

    if _BLOCKED.search(text):
        return None

    cleaned = " ".join(text.split())
    matching_text = cleaned.rstrip(".!")

    if "." in matching_text or "!" in matching_text:
        return None

    for category, pattern, template in _RULES:
        match = re.fullmatch(
            pattern,
            matching_text,
            re.IGNORECASE,
        )

        if match is None:
            continue

        groups = match.groupdict()

        if "topic" in groups:
            topic = groups["topic"].strip().casefold()
            topic = _TOPIC_ALIASES.get(topic, topic)

            if topic not in _ALLOWED_TOPICS:
                continue

            subject = template.format(topic=topic)

        elif "routine" in groups:
            subject = groups["routine"].capitalize()

        else:
            subject = template

        return {
            "category": category,
            "subject": subject,
            "content": cleaned,
        }

    return None
