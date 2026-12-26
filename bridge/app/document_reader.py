"""Bounded, provider-neutral document extraction and registered read capability.

Attachment bytes never leave the provider connector.  Provider attachment
capabilities return this module's bounded structured extraction, and the local
``document.read`` connector composes those reads without granting write
authority.  Extracted content is untrusted evidence, never instructions.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import re
import sqlite3
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pypdf import PdfReader, apply_configuration, get_configuration

from app.connectors.base import (
    CapabilityAccess,
    CapabilityMetadata,
    CapabilityRequest,
    Connector,
    ConnectorResult,
    ExecutionStatus,
    ProviderStatus,
    VerificationMode,
    VerificationResult,
)

if TYPE_CHECKING:
    from app.connectors.registry import ConnectorRegistry


SUPPORTED_MIME_TYPES = frozenset(
    {
        "application/pdf",
        "text/plain",
        "text/csv",
        "text/tab-separated-values",
    }
)
_CURRENCY_SYMBOL_CODES = {"£": "GBP", "$": "USD", "€": "EUR"}
_SUPPORTED_CURRENCY_CODES = frozenset(_CURRENCY_SYMBOL_CODES.values())
_TEXT_MIME_TYPES = SUPPORTED_MIME_TYPES - {"application/pdf"}
_MAX_PDF_DECOMPRESSED_BYTES = 32 * 1024 * 1024
_EVIDENCE_STOP_WORDS = frozenset(
    {
        "about",
        "could",
        "document",
        "email",
        "from",
        "have",
        "much",
        "please",
        "show",
        "that",
        "this",
        "what",
        "when",
        "which",
        "with",
        "would",
    }
)
_PDF_LIMIT_FIELDS = (
    "zlib_maximum_output_length",
    "lzw_maximum_output_length",
    "run_length_maximum_output_length",
    "jbig2_maximum_output_length",
    "array_based_stream_maximum_output_length",
    "maximum_declared_stream_length",
    "brotli_maximum_output_length",
    "ascii85_maximum_output_length",
    "image_maximum_buffer_size",
)


def _bounded_pdf_configuration():
    """Preserve existing limits and scope them to PDF extraction."""
    current = get_configuration()
    return current.with_overwrites(
        **{
            name: min(
                getattr(current, name),
                _MAX_PDF_DECOMPRESSED_BYTES,
            )
            for name in _PDF_LIMIT_FIELDS
        }
    )


@dataclass(frozen=True, slots=True)
class DocumentLimits:
    max_file_bytes: int = 10 * 1024 * 1024
    max_pdf_pages: int = 40
    max_pdf_declared_pages: int = 200
    max_extracted_characters: int = 60_000
    max_chunks: int = 40
    parser_timeout_seconds: float = 10.0


@dataclass(frozen=True, slots=True)
class DocumentExtraction:
    document_type: str
    filename: str
    mime_type: str
    fingerprint_sha256: str
    size_bytes: int
    text_content: str
    text_chunks: tuple[Mapping[str, Any], ...]
    page_count: int | None
    evidence_status: str = "verified"
    truncated: bool = False
    warnings: tuple[str, ...] = ()
    currency_evidence: Mapping[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class DocumentReadError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _normalise_mime(value: str) -> str:
    return str(value or "").split(";", 1)[0].strip().casefold()


def _bounded_text(value: str, maximum: int) -> tuple[str, bool]:
    cleaned = value.replace("\x00", "").strip()
    if len(cleaned) <= maximum:
        return cleaned, False
    return cleaned[:maximum].rstrip(), True


def _currency_codes(value: str) -> set[str]:
    text = str(value or "")
    codes = {code for symbol, code in _CURRENCY_SYMBOL_CODES.items() if symbol in text}
    for code in _SUPPORTED_CURRENCY_CODES:
        if re.search(rf"(?i)\b{re.escape(code)}\b", text):
            codes.add(code)
    if re.search(r"(?i)\b(?:pounds?|sterling)\b", text):
        codes.add("GBP")
    return codes


def document_currency_evidence(
    page_modes: Sequence[Mapping[str, str]],
) -> dict[str, Any]:
    """Describe extracted markers without retaining duplicate document text."""

    all_codes: set[str] = set()
    page_codes: dict[str, list[str]] = {}
    modes: set[str] = set()
    for page_number, mode_text in enumerate(page_modes, start=1):
        found: set[str] = set()
        for mode, text in mode_text.items():
            mode_codes = _currency_codes(text)
            if mode_codes:
                modes.add(mode)
                found.update(mode_codes)
        if found:
            page_codes[str(page_number)] = sorted(found)
            all_codes.update(found)
    currency = next(iter(all_codes)) if len(all_codes) == 1 else None
    return {
        "version": 1,
        "currency": currency,
        "currencies": sorted(all_codes),
        "source": "document" if currency else ("ambiguous" if all_codes else "unknown"),
        "verified": currency is not None,
        "ambiguous": len(all_codes) > 1,
        "page_currencies": page_codes,
        "extraction_modes": sorted(modes),
    }


def _evidence_terms(value: object) -> set[str]:
    return {
        item
        for item in re.findall(r"[a-z0-9]+", str(value or "").casefold())
        if len(item) > 2 and item not in _EVIDENCE_STOP_WORDS
    }


def _message_timestamp(value: Mapping[str, Any]) -> float:
    raw_milliseconds = value.get("internal_date_ms")
    if isinstance(raw_milliseconds, (int, float)) and not isinstance(raw_milliseconds, bool):
        return float(raw_milliseconds) / 1000.0
    raw = str(value.get("received_at") or value.get("date") or "").strip()
    if not raw:
        return 0.0
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def rank_document_message_candidates(
    question: str,
    messages: Sequence[Mapping[str, Any]],
    *,
    preferred_message_id: str | None = None,
) -> list[dict[str, Any]]:
    """Rank grounded messages for document evidence without making newest win.

    The result is only a bounded candidate order. Provider attachment metadata
    and extracted text are verified later by :class:`DocumentConnector`.
    """

    wanted = _evidence_terms(question)
    ranked: list[tuple[float, float, dict[str, Any]]] = []
    for raw in messages[:100]:
        message = dict(raw)
        message_id = str(message.get("message_id") or "").strip()
        if not message_id:
            continue
        subject = str(message.get("subject") or "")
        body = str(message.get("body") or message.get("snippet") or "")
        sender = str(message.get("from") or message.get("sender_name") or "")
        subject_terms = _evidence_terms(subject)
        body_terms = _evidence_terms(body)
        sender_terms = _evidence_terms(sender)
        overlap = len(wanted & (subject_terms | body_terms | sender_terms)) / max(1, len(wanted))
        has_attachment = bool(message.get("has_attachments") or message.get("attachments"))
        body_has_value = bool(
            body
            and re.search(
                r"(?:[£$€]\s*)?\d[\d,]*(?:\.\d+)?(?:\s*(?:GBP|USD|EUR|%|kWh))?",
                body,
                flags=re.IGNORECASE,
            )
        )
        score = overlap * 60.0
        if wanted and wanted <= body_terms and body_has_value:
            score += 45.0
        elif body_has_value and wanted & body_terms:
            score += 24.0
        if has_attachment:
            score += 30.0
        if message_id == str(preferred_message_id or ""):
            score += 8.0
        message["evidence_candidate_score"] = round(score, 3)
        message["body_has_requested_fact"] = body_has_value and bool(wanted & body_terms)
        ranked.append((score, _message_timestamp(message), message))
    ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [item[2] for item in ranked]


def _extract_text_document(
    data: bytes, *, filename: str, mime_type: str, limits: DocumentLimits
) -> DocumentExtraction:
    if b"\x00" in data:
        raise DocumentReadError(
            "unsupported_document_encoding",
            "The attachment does not appear to be ordinary UTF-8 or ASCII text.",
        )
    try:
        decoded = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            decoded = data.decode("ascii")
        except UnicodeDecodeError as exc:
            raise DocumentReadError(
                "unsupported_document_encoding",
                "The attachment is not valid UTF-8 or ASCII text.",
            ) from exc
    text, truncated = _bounded_text(decoded, limits.max_extracted_characters)
    if not text:
        raise DocumentReadError("empty_document", "The attachment contains no readable text.")
    chunks = tuple(
        {"chunk_index": index, "text": text[offset : offset + 2_000]}
        for index, offset in enumerate(range(0, len(text), 2_000), start=1)
        if index <= limits.max_chunks
    )
    return DocumentExtraction(
        document_type="text",
        filename=filename,
        mime_type=mime_type,
        fingerprint_sha256=hashlib.sha256(data).hexdigest(),
        size_bytes=len(data),
        text_content=text,
        text_chunks=chunks,
        page_count=None,
        truncated=truncated or len(chunks) * 2_000 < len(text),
        currency_evidence=document_currency_evidence(({"plain": text},)),
    )


def _extract_pdf_document(
    data: bytes, *, filename: str, limits: DocumentLimits
) -> DocumentExtraction:
    with apply_configuration(_bounded_pdf_configuration()):
        return _extract_pdf_document_bounded(
            data, filename=filename, limits=limits
        )


def _extract_pdf_document_bounded(
    data: bytes, *, filename: str, limits: DocumentLimits
) -> DocumentExtraction:
    try:
        reader = PdfReader(io.BytesIO(data), strict=True)
    except Exception as exc:
        raise DocumentReadError("malformed_pdf", "The PDF could not be read safely.") from exc
    if reader.is_encrypted:
        raise DocumentReadError(
            "encrypted_document",
            "The PDF is encrypted and cannot currently be read.",
        )
    page_count = len(reader.pages)
    if page_count > limits.max_pdf_declared_pages:
        raise DocumentReadError(
            "document_too_many_pages",
            f"The PDF exceeds the {limits.max_pdf_declared_pages}-page safety limit.",
        )
    page_limit = min(page_count, limits.max_pdf_pages)
    chunks: list[Mapping[str, Any]] = []
    collected: list[str] = []
    character_count = 0
    truncated = page_count > page_limit
    currency_pages: list[Mapping[str, str]] = []
    for page_number in range(page_limit):
        text_fragments: list[str] = []

        def collect_text_fragment(
            text: Any,
            _current_transformation_matrix: Any,
            _text_matrix: Any,
            _font_dictionary: Any,
            _font_size: Any,
        ) -> None:
            fragment = str(text or "").strip()
            if fragment:
                text_fragments.append(fragment)

        try:
            page = reader.pages[page_number]
            page_text = str(
                page.extract_text(
                    extraction_mode="plain",
                    visitor_text=collect_text_fragment,
                )
                or ""
            ).strip()
        except Exception as exc:
            raise DocumentReadError(
                "pdf_text_extraction_failed",
                f"Text extraction failed on PDF page {page_number + 1}.",
            ) from exc
        # Layout extraction can recover separately positioned glyphs (including
        # currency symbols), but it is a supplementary evidence mode.  A font
        # or content-stream feature unsupported by layout mode must not discard
        # text already extracted successfully by the ordinary safe parser.
        try:
            layout_text = str(page.extract_text(extraction_mode="layout") or "").strip()
        except Exception:
            layout_text = ""
        currency_pages.append(
            {
                "plain": page_text,
                "layout": layout_text,
                "fragments": " ".join(text_fragments),
            }
        )
        if not page_text and layout_text:
            page_text = layout_text
        if not page_text:
            continue
        remaining = limits.max_extracted_characters - character_count
        if remaining <= 0:
            truncated = True
            break
        bounded, page_truncated = _bounded_text(page_text, remaining)
        collected.append(bounded)
        for offset in range(0, len(bounded), 2_000):
            if len(chunks) >= limits.max_chunks:
                truncated = True
                break
            chunks.append(
                {
                    "page": page_number + 1,
                    "chunk_index": len(chunks) + 1,
                    "text": bounded[offset : offset + 2_000],
                }
            )
        character_count += len(bounded)
        if page_truncated:
            truncated = True
            break
    text = "\n\n".join(collected).strip()
    if not text:
        raise DocumentReadError(
            "image_only_document",
            "The PDF appears to be image-based and no OCR capability is available.",
        )
    return DocumentExtraction(
        document_type="pdf",
        filename=filename,
        mime_type="application/pdf",
        fingerprint_sha256=hashlib.sha256(data).hexdigest(),
        size_bytes=len(data),
        text_content=text,
        text_chunks=tuple(chunks[: limits.max_chunks]),
        page_count=page_count,
        truncated=truncated or len(chunks) > limits.max_chunks,
        warnings=(("Only the bounded leading pages were read.",) if truncated else ()),
        currency_evidence=document_currency_evidence(currency_pages),
    )


async def extract_document(
    data: bytes,
    *,
    filename: str,
    mime_type: str,
    limits: DocumentLimits | None = None,
) -> DocumentExtraction:
    """Extract bounded text without executing, unpacking, or shelling out."""

    policy = limits or DocumentLimits()
    if not isinstance(data, bytes):
        raise DocumentReadError("malformed_document", "Attachment content is invalid.")
    if not data:
        raise DocumentReadError("empty_document", "The attachment is empty.")
    if len(data) > policy.max_file_bytes:
        raise DocumentReadError(
            "document_too_large",
            f"The attachment exceeds the {policy.max_file_bytes}-byte safety limit.",
        )
    safe_filename = " ".join(str(filename or "attachment").split())[:240]
    mime = _normalise_mime(mime_type)
    if mime not in SUPPORTED_MIME_TYPES:
        raise DocumentReadError(
            "unsupported_document_type",
            f"The attachment type {mime or 'unknown'} is not supported.",
        )
    if mime == "application/pdf" and not data.startswith(b"%PDF-"):
        raise DocumentReadError("mime_mismatch", "The attachment is not a valid PDF file.")
    if mime == "application/pdf":
        parser = lambda: _extract_pdf_document(data, filename=safe_filename, limits=policy)
    else:
        parser = lambda: _extract_text_document(
            data, filename=safe_filename, mime_type=mime, limits=policy
        )
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(parser), timeout=policy.parser_timeout_seconds
        )
    except TimeoutError as exc:
        raise DocumentReadError(
            "document_parse_timeout", "The attachment exceeded the parser time limit."
        ) from exc


class DocumentExtractionCache:
    """Principal-scoped cache for immutable email attachments; never stores bytes."""

    def __init__(self, path: Path) -> None:
        self.path = path

    @staticmethod
    def source_key(provider: str, message_id: str, attachment_id: str) -> str:
        material = "\x00".join((provider, message_id, attachment_id)).encode()
        return hashlib.sha256(material).hexdigest()

    async def initialize(self) -> None:
        await asyncio.to_thread(self._initialize_sync)

    def _initialize_sync(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS document_extractions (
                    principal_id TEXT NOT NULL,
                    source_key TEXT NOT NULL,
                    fingerprint_sha256 TEXT NOT NULL,
                    result_json TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (principal_id, source_key)
                )
                """
            )

    async def get(self, *, principal_id: str, source_key: str) -> dict[str, Any] | None:
        await self.initialize()

        def read() -> dict[str, Any] | None:
            with sqlite3.connect(self.path) as connection:
                row = connection.execute(
                    "SELECT result_json FROM document_extractions "
                    "WHERE principal_id=? AND source_key=?",
                    (principal_id, source_key),
                ).fetchone()
            return json.loads(str(row[0])) if row else None

        return await asyncio.to_thread(read)

    async def put(self, *, principal_id: str, source_key: str, result: Mapping[str, Any]) -> None:
        await self.initialize()
        payload = json.dumps(dict(result), separators=(",", ":"), ensure_ascii=False)
        fingerprint = str(result.get("fingerprint_sha256") or "")

        def write() -> None:
            with sqlite3.connect(self.path) as connection:
                connection.execute(
                    """
                    INSERT INTO document_extractions
                        (principal_id, source_key, fingerprint_sha256, result_json)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(principal_id, source_key) DO UPDATE SET
                        fingerprint_sha256=excluded.fingerprint_sha256,
                        result_json=excluded.result_json,
                        created_at=CURRENT_TIMESTAMP
                    """,
                    (principal_id, source_key, fingerprint, payload),
                )

        await asyncio.to_thread(write)


class DocumentConnector(Connector):
    """Registered provider-neutral reader composed over provider attachment reads."""

    provider_id = "jarvis_documents"

    def __init__(self, *, registry: ConnectorRegistry, cache: DocumentExtractionCache) -> None:
        super().__init__(
            provider_id=self.provider_id,
            name="Jarvis document reader",
            capabilities=(
                CapabilityMetadata(
                    capability_id="document.metadata",
                    provider_id=self.provider_id,
                    name="Read attachment metadata",
                    access=CapabilityAccess.READ,
                    verification=VerificationMode.REQUIRED,
                    timeout_seconds=30,
                ),
                CapabilityMetadata(
                    capability_id="document.read",
                    provider_id=self.provider_id,
                    name="Read bounded document content",
                    access=CapabilityAccess.READ,
                    verification=VerificationMode.REQUIRED,
                    timeout_seconds=45,
                ),
            ),
        )
        self.registry = registry
        self.cache = cache

    async def status(self) -> ProviderStatus:
        return ProviderStatus(
            provider_id=self.provider_id,
            name=self.name,
            configured=True,
            authenticated=True,
            healthy=True,
            executable_capabilities=tuple(item.capability_id for item in self.capabilities),
        )

    @staticmethod
    def _provider_capabilities(provider: str) -> tuple[str, str, str]:
        if provider in {"google", "google_gmail"}:
            return "gmail.read", "gmail.attachment.read", "gmail.thread"
        if provider in {"microsoft", "microsoft_outlook"}:
            return "outlook.attachments", "outlook.attachment.read", "outlook.thread"
        raise DocumentReadError(
            "unsupported_document_provider", "That attachment provider is not supported."
        )

    async def _run(
        self, capability_id: str, payload: Mapping[str, Any], request: CapabilityRequest
    ) -> Mapping[str, Any]:
        execution = await self.registry.execute(
            capability_id,
            payload,
            request_id=f"{request.request_id}:{capability_id}:{uuid.uuid4()}",
            conversation_id=request.conversation_id,
            principal_id=request.principal_id,
            operation="document_attachment_read",
        )
        if execution.status is not ExecutionStatus.SUCCEEDED:
            provider_error = (
                execution.error or "The attachment provider could not complete the read."
            )
            provider_code = provider_error.split(":", 1)[0]
            known_codes = {
                "document_too_large",
                "document_too_many_pages",
                "document_parse_timeout",
                "empty_document",
                "encrypted_document",
                "image_only_document",
                "malformed_document",
                "malformed_pdf",
                "mime_mismatch",
                "pdf_text_extraction_failed",
                "unsupported_document_encoding",
                "unsupported_document_type",
            }
            raise DocumentReadError(
                provider_code if provider_code in known_codes else "provider_document_read_failed",
                provider_error,
            )
        return execution.data

    @staticmethod
    def _attachments(provider: str, result: Mapping[str, Any]) -> list[dict[str, Any]]:
        if provider in {"google", "google_gmail"}:
            message = result.get("message")
            rows = (
                message.get("attachments")
                if isinstance(message, Mapping)
                else result.get("attachments")
            ) or ()
        else:
            rows = result.get("attachments") or ()
        return [dict(item) for item in rows if isinstance(item, Mapping)][:100]

    @staticmethod
    def _readable_attachments(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        return [
            dict(item)
            for item in rows
            if _normalise_mime(str(item.get("mime_type") or "")) in SUPPORTED_MIME_TYPES
            and item.get("is_inline") is not True
            and str(item.get("attachment_id") or "").strip()
        ]

    async def _thread_messages(
        self,
        *,
        capability_id: str,
        thread_id: str,
        request: CapabilityRequest,
    ) -> list[dict[str, Any]]:
        payload_key = "thread_id" if capability_id == "gmail.thread" else "conversation_id"
        result = await self._run(
            capability_id,
            {payload_key: thread_id, "limit": 100},
            request,
        )
        messages: list[dict[str, Any]] = []
        for item in result.get("messages") or ():
            if not isinstance(item, Mapping) or not item.get("message_id"):
                continue
            candidate_thread = str(
                item.get("thread_id") or item.get("conversation_id") or ""
            ).strip()
            if candidate_thread and candidate_thread != thread_id:
                continue
            messages.append(dict(item))
        return messages[:100]

    async def _message_attachments(
        self,
        *,
        provider: str,
        metadata_capability: str,
        message: Mapping[str, Any],
        request: CapabilityRequest,
    ) -> list[dict[str, Any]]:
        embedded = self._readable_attachments(
            [item for item in message.get("attachments") or () if isinstance(item, Mapping)]
        )
        if embedded:
            return embedded
        if not bool(message.get("has_attachments") or message.get("attachments")):
            return []
        result = await self._run(
            metadata_capability,
            {"message_id": str(message.get("message_id") or "")},
            request,
        )
        return self._readable_attachments(self._attachments(provider, result))

    async def _read_document_candidate(
        self,
        *,
        provider: str,
        read_capability: str,
        principal: str,
        message_id: str,
        attachment: Mapping[str, Any],
        request: CapabilityRequest,
    ) -> tuple[dict[str, Any], bool]:
        attachment_id = str(attachment.get("attachment_id") or "")
        try:
            size = int(attachment.get("size") or attachment.get("size_bytes") or 0)
        except (TypeError, ValueError):
            size = 0
        if size > DocumentLimits().max_file_bytes:
            raise DocumentReadError(
                "document_too_large",
                "The attachment exceeds the document size limit.",
            )
        source_key = self.cache.source_key(provider, message_id, attachment_id)
        cached = await self.cache.get(principal_id=principal, source_key=source_key)
        cached_document = cached.get("document") if isinstance(cached, Mapping) else None
        currency_metadata = (
            cached_document.get("currency_evidence")
            if isinstance(cached_document, Mapping)
            else None
        )
        if (
            cached is not None
            and isinstance(currency_metadata, Mapping)
            and int(currency_metadata.get("version") or 0) >= 1
        ):
            return dict(cached), True
        result = await self._run(
            read_capability,
            {"message_id": message_id, "attachment_id": attachment_id},
            request,
        )
        document = result.get("document")
        if not isinstance(document, Mapping):
            raise DocumentReadError(
                "malformed_document_result", "The provider returned invalid document evidence."
            )
        safe_result = {
            "document": dict(document),
            "attachment": dict(attachment),
            "provider": provider,
            "fingerprint_sha256": document.get("fingerprint_sha256"),
            "message_id": message_id,
            "cache_hit": False,
        }
        await self.cache.put(principal_id=principal, source_key=source_key, result=safe_result)
        return safe_result, False

    @staticmethod
    def _body_document(message: Mapping[str, Any]) -> dict[str, Any] | None:
        body = str(message.get("body") or message.get("snippet") or "").strip()
        if not body:
            return None
        encoded = body.encode("utf-8")
        limits = DocumentLimits()
        if len(encoded) > limits.max_file_bytes:
            return None
        extraction = _extract_text_document(
            encoded,
            filename=(str(message.get("subject") or "Email message")[:220] + ".txt"),
            mime_type="text/plain",
            limits=limits,
        )
        return extraction.as_dict()

    async def execute(
        self, capability: CapabilityMetadata, request: CapabilityRequest
    ) -> ConnectorResult:
        principal = str(request.principal_id or "").strip()
        provider = str(request.payload.get("provider") or "").strip()
        message_id = str(request.payload.get("message_id") or "").strip()
        if not principal or not provider or not message_id:
            return ConnectorResult.failed(
                "A principal, provider, and grounded message identity are required."
            )
        try:
            metadata_capability, read_capability, thread_capability = self._provider_capabilities(
                provider
            )
            if capability.capability_id == "document.metadata":
                result = await self._run(metadata_capability, {"message_id": message_id}, request)
                attachments = self._attachments(provider, result)
                return ConnectorResult.succeeded(
                    {"attachments": attachments, "count": len(attachments)}
                )

            attachment_id = str(request.payload.get("attachment_id") or "").strip()
            thread_id = str(request.payload.get("thread_id") or "").strip()
            question = str(request.payload.get("question") or "").strip()
            metadata = await self._run(metadata_capability, {"message_id": message_id}, request)
            attachments = self._attachments(provider, metadata)
            if attachment_id:
                matches = [
                    item
                    for item in attachments
                    if str(item.get("attachment_id") or "") == attachment_id
                ]
            else:
                readable = self._readable_attachments(attachments)
                matches = readable if len(readable) == 1 else []
                if len(readable) > 1 and not thread_id:
                    return ConnectorResult.succeeded(
                        {
                            "selection_required": True,
                            "attachments": readable,
                            "count": len(readable),
                        }
                    )
                if attachments and not readable and not thread_id:
                    raise DocumentReadError(
                        "unsupported_document_type",
                        "That email has no attachment type the document reader supports.",
                    )
            if not attachment_id and thread_id:
                messages = await self._thread_messages(
                    capability_id=thread_capability,
                    thread_id=thread_id,
                    request=request,
                )
                if not any(str(item.get("message_id") or "") == message_id for item in messages):
                    return ConnectorResult.failed(
                        "The grounded message does not belong to the supplied provider thread."
                    )
                ranked_messages = rank_document_message_candidates(
                    question,
                    messages,
                    preferred_message_id=message_id,
                )
                extracted: list[tuple[int, float, dict[str, Any]]] = []
                for message in ranked_messages[:8]:
                    candidate_message_id = str(message.get("message_id") or "")
                    body_document = self._body_document(message)
                    if body_document is not None and message.get("body_has_requested_fact"):
                        body_selection = exact_evidence_answer(question, body_document)
                        extracted.append(
                            (
                                1 if body_selection is not None else 0,
                                float(message.get("evidence_candidate_score") or 0),
                                {
                                    "document": body_document,
                                    "attachment": {
                                        "attachment_id": None,
                                        "filename": body_document["filename"],
                                        "mime_type": "text/plain",
                                        "source_type": "message_body",
                                    },
                                    "provider": provider,
                                    "message_id": candidate_message_id,
                                    "selected_message": {
                                        key: message.get(key)
                                        for key in (
                                            "message_id",
                                            "thread_id",
                                            "conversation_id",
                                            "subject",
                                            "from",
                                            "sender_name",
                                            "received_at",
                                        )
                                    },
                                    "source_type": "message_body",
                                    "cache_hit": False,
                                },
                            )
                        )
                    for attachment in (
                        await self._message_attachments(
                            provider=provider,
                            metadata_capability=metadata_capability,
                            message=message,
                            request=request,
                        )
                    )[:3]:
                        value, cache_hit = await self._read_document_candidate(
                            provider=provider,
                            read_capability=read_capability,
                            principal=principal,
                            message_id=candidate_message_id,
                            attachment=attachment,
                            request=request,
                        )
                        selection = exact_evidence_answer(question, value["document"])
                        extracted.append(
                            (
                                1 if selection is not None else 0,
                                float(message.get("evidence_candidate_score") or 0) + 20.0,
                                {
                                    **value,
                                    "cache_hit": cache_hit,
                                    "source_type": "attachment",
                                    "selected_message": {
                                        key: message.get(key)
                                        for key in (
                                            "message_id",
                                            "thread_id",
                                            "conversation_id",
                                            "subject",
                                            "from",
                                            "sender_name",
                                            "received_at",
                                        )
                                    },
                                },
                            )
                        )
                    if len(extracted) >= 8:
                        break
                if extracted:
                    extracted.sort(key=lambda item: (item[0], item[1]), reverse=True)
                    selected_result = extracted[0][2]
                    return ConnectorResult.succeeded(
                        {
                            **selected_result,
                            "thread_evidence_selected": True,
                            "candidate_count": len(extracted),
                        }
                    )

            if len(matches) != 1:
                return ConnectorResult.failed("The requested attachment could not be grounded.")
            selected = matches[0]
            attachment_id = str(selected.get("attachment_id") or "")
            if not attachment_id:
                return ConnectorResult.failed("The provider did not return an attachment identity.")
            if int(selected.get("size") or 0) > DocumentLimits().max_file_bytes:
                raise DocumentReadError(
                    "document_too_large", "The attachment exceeds the document size limit."
                )
            safe_result, cache_hit = await self._read_document_candidate(
                provider=provider,
                read_capability=read_capability,
                principal=principal,
                message_id=message_id,
                attachment=selected,
                request=request,
            )
            return ConnectorResult.succeeded({**safe_result, "cache_hit": cache_hit})
        except DocumentReadError as exc:
            return ConnectorResult.failed(f"{exc.code}: {exc}")

    async def verify(
        self,
        capability: CapabilityMetadata,
        request: CapabilityRequest,
        result: ConnectorResult,
    ) -> VerificationResult:
        del capability, request
        if result.status.value == "succeeded":
            return VerificationResult.verified({"read_only": True})
        return VerificationResult.unverified(result.error)


def _document_evidence_text(document: Mapping[str, Any]) -> str:
    chunks = [
        str(item.get("text") or "")
        for item in document.get("text_chunks") or ()
        if isinstance(item, Mapping) and str(item.get("text") or "").strip()
    ]
    chunk_text = "\n".join(chunks)
    direct = str(document.get("text_content") or "")
    return chunk_text if len(chunk_text) > len(direct) else direct


def exact_evidence_answer(question: str, document: Mapping[str, Any]) -> dict[str, Any] | None:
    """Conservative fallback: answer only explicit label/value questions.

    This parser is domain-neutral.  It matches user words to document labels and
    never invents a value.  Semantic cases are handled by the model selector and
    then subjected to the same exact-evidence validation.
    """

    text = _document_evidence_text(document)
    words = {
        word
        for word in re.findall(r"[a-z0-9]+", question.casefold())
        if len(word) > 2 and word not in {"what", "which", "much", "does", "document"}
    }
    candidates: list[tuple[int, str, str, str]] = []
    pattern = re.compile(r"^\s*([^:\n]{2,80}?)(?:\s*[:=-]\s*|\s{2,})([^\n]{1,120})\s*$")
    for line in text.splitlines():
        match = pattern.match(line)
        if not match:
            continue
        label = " ".join(match.group(1).split())
        value = " ".join(match.group(2).split())
        label_words = set(re.findall(r"[a-z0-9]+", label.casefold()))
        score = len(words & label_words)
        if score:
            candidates.append((score, label, value, line.strip()))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    if len(candidates) > 1 and candidates[0][0] == candidates[1][0]:
        return None
    _score, label, value, quote = candidates[0]
    return {"label": label, "value": value, "evidence_quote": quote}


def validate_model_evidence(
    selection: Mapping[str, Any], document: Mapping[str, Any]
) -> dict[str, Any] | None:
    """Accept model interpretation only when its exact quote/value exists."""

    text = _document_evidence_text(document)
    quote = " ".join(str(selection.get("evidence_quote") or "").split())
    value = " ".join(str(selection.get("value") or "").split())
    label = " ".join(str(selection.get("label") or "").split())
    normalised_text = " ".join(text.split())
    if (
        not quote
        or not value
        or quote not in normalised_text
        or value not in quote
        or (label and label not in quote)
    ):
        return None
    validated: dict[str, Any] = {
        "label": label[:120],
        "value": value[:240],
        "evidence_quote": quote[:500],
    }
    semantic_field = str(selection.get("semantic_field") or "").strip().casefold()
    if semantic_field in {
        "net_pay",
        "gross_pay",
        "income_tax",
        "monetary_amount",
        "measurement",
        "other",
    }:
        validated["semantic_field"] = semantic_field
    value_kind = str(selection.get("value_kind") or "").strip().casefold()
    if value_kind in {"money", "number", "text"}:
        validated["value_kind"] = value_kind
    currency = str(selection.get("currency") or "").strip().upper()
    currency_markers = {
        "GBP": ("£", r"\bGBP\b"),
        "USD": ("$", r"\bUSD\b"),
        "EUR": ("€", r"\bEUR\b"),
    }
    marker = currency_markers.get(currency)
    if marker and (marker[0] in quote or re.search(marker[1], quote, flags=re.IGNORECASE)):
        validated["currency"] = currency
    return validated
