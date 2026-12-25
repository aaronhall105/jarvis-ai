"""Conservative explicit memory authorisation."""

import re


_REMEMBER = re.compile(
    r"^(?:(?:hey\s+)?jarvis[\s,:]+)?"
    r"(?:(?:please|can you|could you)\s+)?"
    r"remember(?:\s+that)?\s+"
    r"(?P<content>.+)$",
    re.IGNORECASE,
)


def extract_explicit_memory(user_text):
    """Extract an explicit memory request from original user input."""

    if not isinstance(user_text, str):
        return None

    text = user_text.strip()

    if not text or len(text) > 2200:
        return None

    if any(character in text for character in "\r\n\x00"):
        return None

    match = _REMEMBER.fullmatch(text)

    if match is None:
        return None

    content = match.group("content").strip()

    if not content or len(content) > 2000:
        return None

    if content.casefold() in {
        "this",
        "that",
        "it",
        "everything",
        "the above",
        "what i said",
    }:
        return None

    return content


class MemoryWriteAuthorisation:
    """Single-use authorisation bound to a user and turn."""

    def __init__(self, account, turn_id, user_text):
        self._account = account
        self._turn_id = turn_id
        self._content = extract_explicit_memory(user_text)
        self._consumed = False

    def consume(self, account, turn_id, proposed_content):
        if self._consumed:
            return None

        if not self._account or not self._turn_id:
            return None

        if account != self._account:
            return None

        if turn_id != self._turn_id:
            return None

        if self._content is None:
            return None

        if proposed_content != self._content:
            return None

        self._consumed = True

        return self._content


def get_current_memory_request(
    account,
    context,
    session,
    chat_log,
    user_content_type,
):
    """Resolve an explicit request from the active conversation."""

    if not account or context is None:
        return None

    if context.user_id != account:
        return None

    if context.parent_id is not None:
        return None

    if not context.id:
        return None

    if session is None or chat_log is None:
        return None

    if session.user_id != account:
        return None

    if session.conversation_id != chat_log.conversation_id:
        return None

    if not chat_log.turn_active:
        return None

    start = chat_log.turn_start
    boundary = chat_log.llm_input_provided_index

    if type(start) is not int or type(boundary) is not int:
        return None

    if not 1 <= start < boundary <= len(chat_log.content):
        return None

    messages = chat_log.content[start:boundary]

    if len(messages) != 1:
        return None

    message = messages[0]

    if not isinstance(message, user_content_type):
        return None

    if message.role != "user":
        return None

    # Reject turns containing subsequently injected user messages.
    if any(
        isinstance(item, user_content_type)
        for item in chat_log.content[boundary:]
    ):
        return None

    content = extract_explicit_memory(message.content)

    if content is None:
        return None

    return {
        "account": account,
        "conversation_id": session.conversation_id,
        "turn_id": context.id,
        "turn_start": start,
        "content": content,
    }


class MemoryWriteRegistry:
    """Prevent repeated memory writes within authenticated turns."""

    def __init__(self, capacity=10000):
        import threading

        self._lock = threading.Lock()
        self._consumed = set()
        self._capacity = capacity

    def consume(self, request, proposed_content):
        if not isinstance(request, dict):
            return None

        if proposed_content != request.get("content"):
            return None

        key = (
            request.get("account"),
            request.get("conversation_id"),
            request.get("turn_id"),
            request.get("turn_start"),
        )

        if any(value is None for value in key):
            return None

        with self._lock:
            if key in self._consumed:
                return None

            if len(self._consumed) >= self._capacity:
                return None

            self._consumed.add(key)

            return request["content"]
