"""Conservative equivalence checks for recognised memory facts."""

import re

if __package__:
    from .memory_candidates import extract_memory_candidate
else:
    from memory_candidates import extract_memory_candidate


def normalise_text(value):
    if not isinstance(value, str):
        return ""

    return " ".join(
        value.casefold().strip().rstrip(".!?").split()
    )


def extract_fact_value(content):
    candidate = extract_memory_candidate(content)

    if candidate is None:
        return None

    text = normalise_text(content)
    subject = candidate["subject"]
    category = candidate["category"]

    if subject.startswith("Favourite "):
        patterns = (
            r"my favou?rite [a-z -]+? (?:is|are) (.+)",
            r"(.+) (?:is|are) my favou?rite [a-z -]+",
        )

    elif subject == "Employment":
        patterns = (
            r"i (?:now )?work (?:for|at) (.+)",
            r"i(?: am|'m|’m) employed by (.+)",
        )

    elif subject == "Occupation":
        patterns = (
            r"i (?:now )?work as (.+)",
        )

    elif subject == "Project name":
        patterns = (
            r"my project is (?:called|named) (.+)",
        )

    elif subject in {
        "Wake up", "Go to bed",
        "Start work", "Finish work",
    }:
        patterns = (
            r"i (?:usually|normally|typically) "
            + re.escape(subject.casefold())
            + r" at (.+)",
        )

    else:
        return None

    for pattern in patterns:
        match = re.fullmatch(pattern, text)

        if match:
            value = normalise_text(match.group(1))

            if value:
                return (
                    category,
                    subject.casefold(),
                    value,
                )

    return None


def equivalent_memory(existing, proposed):
    """Return true only when equivalence can be established."""

    left = normalise_text(existing)
    right = normalise_text(proposed)

    if not left or not right:
        return False

    if left == right:
        return True

    left_fact = extract_fact_value(existing)
    right_fact = extract_fact_value(proposed)

    return (
        left_fact is not None
        and right_fact is not None
        and left_fact == right_fact
    )
