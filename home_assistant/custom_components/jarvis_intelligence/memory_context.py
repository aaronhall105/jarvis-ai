"""Conservative contextual memory retrieval planning."""

import re


_PERSONAL_REFERENCE = re.compile(
    r"\b(?:my|mine|myself|our|ours)\b",
    re.IGNORECASE,
)

_EXPLICIT_RECALL = re.compile(
    r"\b(?:remember|recall|saved memories|"
    r"know about me|know about us)\b",
    re.IGNORECASE,
)

_RECOMMENDATION = re.compile(
    r"\b(?:recommend|suggest|recommendation|"
    r"what should i|help me choose)\b",
    re.IGNORECASE,
)

_CONTEXT_DOMAINS = (
    (
        re.compile(
            r"\b(?:server|ubuntu|docker|linux|"
            r"computer|hardware|network|ram|gpu)\b",
            re.IGNORECASE,
        ),
        "server hardware operating system configuration",
    ),
    (
        re.compile(
            r"\b(?:smart home|home assistant|"
            r"automation|cameras|lighting|speakers)\b",
            re.IGNORECASE,
        ),
        "smart home devices integrations",
    ),
    (
        re.compile(
            r"\b(?:dinner|lunch|breakfast|"
            r"meal|food|restaurant|eat|cook)\b",
            re.IGNORECASE,
        ),
        "food preferences favourite cuisine",
    ),
    (
        re.compile(
            r"\b(?:job|career|employment|"
            r"qualifications|cv|resume|occupation)\b",
            re.IGNORECASE,
        ),
        "employment occupation qualifications experience",
    ),
    (
        re.compile(
            r"\b(?:project|assistant|jarvis|"
            r"development|repository)\b",
            re.IGNORECASE,
        ),
        "project development configuration",
    ),
    (
        re.compile(
            r"\b(?:routine|schedule|wake up|"
            r"bedtime|start work|finish work)\b",
            re.IGNORECASE,
        ),
        "daily routine schedule",
    ),
)

_BLOCKED = re.compile(
    r"\b(?:password|passcode|private key|"
    r"api key|access token|bank account|"
    r"credit card|security code|"
    r"diagnosis|medication|medical|"
    r"religion|political|sexual orientation)\b",
    re.IGNORECASE,
)


def plan_context_retrieval(user_text):
    """Return a bounded retrieval plan or no retrieval."""

    if not isinstance(user_text, str):
        return None

    if any(ord(char) < 32 for char in user_text):
        return None

    text = " ".join(user_text.split())

    if not text or len(text) > 500:
        return None

    if _BLOCKED.search(text):
        return None

    personal = bool(_PERSONAL_REFERENCE.search(text))
    recall = bool(_EXPLICIT_RECALL.search(text))
    recommendation = bool(_RECOMMENDATION.search(text))

    domains = [query for pattern, query in _CONTEXT_DOMAINS if pattern.search(text)]

    if not (personal or recall or recommendation):
        return None

    if not domains and not recall:
        return None

    queries = [text]

    for query in domains[:2]:
        if query not in queries:
            queries.append(query)

    return {
        "queries": queries,
        "max_results": 3,
        "max_context_chars": 1500,
    }
