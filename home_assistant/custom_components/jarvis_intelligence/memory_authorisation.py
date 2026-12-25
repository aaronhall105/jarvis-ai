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


def get_current_user_request(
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

    if getattr(session, "in_use", 0) < 1:
        return None

    active_api = getattr(chat_log, "llm_api", None)

    if active_api is None:
        return None

    active_llm_context = getattr(
        active_api, "llm_context", None
    )

    if active_llm_context is None:
        return None

    active_context = getattr(
        active_llm_context, "context", None
    )

    if active_context is not context:
        return None

    if active_context.user_id != account:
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

    content = message.content

    if not isinstance(content, str):
        return None

    if not content.strip() or len(content) > 2200:
        return None

    return {
        "account": account,
        "conversation_id": session.conversation_id,
        "turn_id": context.id,
        "turn_start": start,
        "content": content,
    }


class MemoryWriteRegistry:
    """Session-scoped single-use memory authorisation."""

    def __init__(self, capacity=10000):
        import threading

        self._lock = threading.Lock()
        self._consumed = set()
        self._capacity = capacity

    def release_session(self, account, conversation_id):
        with self._lock:
            self._consumed = {
                key for key in self._consumed
                if key[:2] != (account, conversation_id)
            }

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


def get_current_memory_request(
    account,
    context,
    session,
    chat_log,
    user_content_type,
):
    request = get_current_user_request(
        account,
        context,
        session,
        chat_log,
        user_content_type,
    )

    if request is None:
        return None

    content = extract_explicit_memory(
        request["content"]
    )

    if content is None:
        return None

    return {**request, "content": content}


def classify_memory_confirmation(user_text):
    """Recognise explicit confirmation or cancellation."""

    if not isinstance(user_text, str):
        return None

    text = user_text.strip().casefold()

    text = text.rstrip(".!")

    if text in {
        "confirm memory",
        "confirm memory save",
        "yes, save it",
        "yes save it",
        "save this memory",
    }:
        return "confirm"

    if text in {
        "cancel memory",
        "cancel memory save",
        "no, don't save it",
        "no don't save it",
        "do not save this memory",
    }:
        return "cancel"

    return None


def proposal_confirmation_code(proposal_id):
    if not isinstance(proposal_id, str):
        raise ValueError("Invalid proposal identifier")

    if not re.fullmatch(r"[a-f0-9]{32}", proposal_id):
        raise ValueError("Invalid proposal identifier")

    return proposal_id[:8]


def verify_proposal_confirmation(user_text, proposal_id):
    if not isinstance(user_text, str):
        return False

    try:
        code = proposal_confirmation_code(proposal_id)
    except ValueError:
        return False

    expected = f"confirm memory {code}"

    return (
        user_text.strip().casefold().rstrip(".!")
        == expected
    )


def memory_confirmation_prompt(proposal):
    """Generate the exact confirmation prompt."""

    return (
        f"Save this private memory? "
        f"Category: {proposal.category}. "
        f"Subject: {proposal.subject}. "
        f"Content: {proposal.content} "
        f"Say 'Yes, save it' to confirm."
    )


def verify_natural_confirmation(
    request,
    proposal,
    chat_log,
    assistant_type,
    tool_result_type,
):
    """Bind natural confirmation to the preceding proposal."""

    if request["account"] != proposal.account:
        return False

    if request["conversation_id"] != proposal.conversation_id:
        return False

    if request["turn_id"] == proposal.turn_id:
        return False

    import re

    confirmation = request["content"].strip().casefold()
    confirmation = re.sub(r"[,!.?]", " ", confirmation)
    confirmation = " ".join(confirmation.split())

    if confirmation not in {
        "yes save it",
        "yes please save it",
        "confirm memory",
        "save it",
    }:
        return False

    start = request["turn_start"]

    if start < 3:
        return False

    previous = chat_log.content[start - 1]

    if not isinstance(previous, assistant_type):
        return False

    if previous.tool_calls:
        return False

    if previous.content != memory_confirmation_prompt(
        proposal
    ):
        return False

    result = chat_log.content[start - 2]

    if not isinstance(result, tool_result_type):
        return False

    if result.tool_name != "jarvis_personal_memory_remember":
        return False

    if result.result.error:
        return False

    data = result.result.data

    return (
        data.get("success") is True
        and data.get("saved") is False
        and data.get("proposal_id") == proposal.proposal_id
        and data.get("category") == proposal.category
        and data.get("subject") == proposal.subject
        and data.get("content") == proposal.content
    )
