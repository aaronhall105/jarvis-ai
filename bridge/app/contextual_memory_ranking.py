"""Conservative relevance ranking for contextual personal memory."""

import re


_DOMAIN_PATTERNS = {
    "technology": re.compile(
        r"\b(?:server|ubuntu|docker|linux|computer|"
        r"hardware|network|ram|gpu|processor|storage)\b",
        re.I,
    ),
    "smart_home": re.compile(
        r"\b(?:smart home|home assistant|automation|"
        r"camera|cameras|lighting|speakers|reolink)\b",
        re.I,
    ),
    "food": re.compile(
        r"\b(?:food|dinner|lunch|breakfast|meal|"
        r"restaurant|cuisine|cook|eat|fruit)\b",
        re.I,
    ),
    "employment": re.compile(
        r"\b(?:job|career|employment|employer|"
        r"occupation|qualifications|cv|resume|work)\b",
        re.I,
    ),
    "project": re.compile(
        r"\b(?:project|jarvis|assistant|"
        r"development|repository)\b",
        re.I,
    ),
    "routine": re.compile(
        r"\b(?:routine|schedule|wake up|"
        r"go to bed|bedtime|start work|finish work)\b",
        re.I,
    ),
}

_BLOCKED = re.compile(
    r"\b(?:password|passcode|pin|secret|"
    r"private key|api key|access token|"
    r"bank account|credit card|"
    r"medical|diagnosis|medication|"
    r"religion|political|sexual orientation|"
    r"phone number|email address|"
    r"date of birth|home address)\b",
    re.I,
)

_STOP_WORDS = {
    "the",
    "and",
    "for",
    "with",
    "about",
    "what",
    "which",
    "should",
    "could",
    "would",
    "help",
    "please",
    "improve",
    "recommend",
    "suggest",
    "something",
    "favourite",
    "favorite",
    "preferences",
    "preference",
    "personal",
    "general",
    "configuration",
    "information",
}


def tokens(text):
    return {
        word
        for word in re.findall(r"[a-z0-9]+", text.casefold())
        if len(word) >= 3 and word not in _STOP_WORDS
    }


def domains(text):
    return {name for name, pattern in _DOMAIN_PATTERNS.items() if pattern.search(text)}


def relevance_score(query, record):
    """Score an eligible record against the original request."""

    if not isinstance(query, str) or not query.strip():
        return 0

    if _BLOCKED.search(query):
        return 0

    subject = record.get("subject")
    content = record.get("content")

    if not isinstance(subject, str):
        return 0

    if not isinstance(content, str):
        return 0

    text = f"{subject} {content}"

    if _BLOCKED.search(text):
        return 0

    query_domains = domains(query)
    record_domains = domains(text)

    shared_domains = query_domains & record_domains

    subject_matches = tokens(query) & tokens(subject)
    content_matches = tokens(query) & tokens(content)

    if query_domains and not shared_domains:
        return 0

    if not shared_domains and not subject_matches:
        return 0

    return len(shared_domains) * 25 + len(subject_matches) * 15 + len(content_matches) * 5
