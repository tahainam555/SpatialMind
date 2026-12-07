"""LLM providers for the Scene Understanding agent.

A provider turns (system instructions, user prompt, optional images) into raw JSON text.
Keeping the provider behind a tiny interface means the agent, the CI pipeline and the tests
never depend on a specific vendor: ``MockProvider`` is a deterministic rule-based parser,
``GeminiProvider`` calls Google's Gemini API (text + vision).
"""

from __future__ import annotations

import base64
import binascii
import json
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from spatialmind.catalog import CATALOG, get_entry, normalize_category
from spatialmind.config import Settings

ALLOWED_IMAGE_TYPES = ("image/png", "image/jpeg", "image/webp")
MAX_IMAGE_BYTES = 4 * 1024 * 1024
# HTTP codes worth retrying: rate limit and temporary server overload.
TRANSIENT_CODES = frozenset({429, 500, 503, 504})


@dataclass(frozen=True)
class ImageInput:
    """An image passed to a vision-capable model (reference photo or rendered scene)."""

    data: bytes
    mime_type: str = "image/png"

    @classmethod
    def from_data_url(cls, value: str) -> ImageInput:
        """Parse ``data:image/png;base64,....`` (or bare base64, assumed PNG)."""
        mime = "image/png"
        payload = value
        match = re.match(r"data:([\w/+.-]+);base64,(.*)", value, re.DOTALL)
        if match:
            mime, payload = match.group(1).lower(), match.group(2)
        if mime not in ALLOWED_IMAGE_TYPES:
            raise ValueError(f"unsupported image type {mime}; use PNG, JPEG or WebP")
        try:
            data = base64.b64decode(payload, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("image is not valid base64") from exc
        if not data:
            raise ValueError("image is empty")
        if len(data) > MAX_IMAGE_BYTES:
            raise ValueError("image is larger than 4 MB")
        return cls(data=data, mime_type=mime)


class LLMProvider(Protocol):
    name: str

    def generate_json(self, system: str, prompt: str, images: Sequence[ImageInput] = ()) -> str: ...


def supports_vision(provider: LLMProvider) -> bool:
    return bool(getattr(provider, "supports_vision", False))


# -- Gemini ---------------------------------------------------------------------------


class GeminiProvider:
    name = "gemini"
    supports_vision = True

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-3.5-flash-lite",
        client: Any = None,
        *,
        max_attempts: int = 4,
        backoff_s: float = 1.5,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._api_key = api_key
        self.model = model
        self._client = client
        self.max_attempts = max(1, max_attempts)
        self.backoff_s = backoff_s
        self._sleep = sleep

    def _get_client(self) -> Any:
        if self._client is None:
            from google import genai

            self._client = genai.Client(api_key=self._api_key)
        return self._client

    def generate_json(self, system: str, prompt: str, images: Sequence[ImageInput] = ()) -> str:
        from google.genai import types

        config = types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            temperature=0.1,
        )
        contents: Any = prompt
        if images:
            contents = [
                *(types.Part.from_bytes(data=img.data, mime_type=img.mime_type) for img in images),
                prompt,
            ]
        for attempt in range(self.max_attempts):
            try:
                response = self._get_client().models.generate_content(
                    model=self.model,
                    contents=contents,
                    config=config,
                )
                return str(response.text)
            except Exception as exc:
                # Gemini sheds load with 503 "high demand" / 429; those clear within seconds.
                last = attempt == self.max_attempts - 1
                if last or getattr(exc, "code", None) not in TRANSIENT_CODES:
                    raise
                self._sleep(self.backoff_s * 2**attempt)
        raise AssertionError("unreachable")  # pragma: no cover


# -- Deterministic mock ---------------------------------------------------------------

_NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4}
_NEAR_WORDS = r"\b(?:near|close to|by)\b"
_AWAY_WORDS = r"\b(?:away from|far from|far away from)\b"
_BESIDE_WORDS = r"\b(?:beside|next to|alongside|flanking|on (?:either|each|both) sides? of)\b"
_OPPOSITE_WORDS = r"\b(?:opposite(?: to)?|across from)\b"
_FACING_WORDS = r"\b(?:facing|faces|that faces|turned towards)\b"
_ON_WORDS = r"\b(?:on top of|on|upon)\s+(?:the |a |an |each |every |both )?"
# Relation phrases checked per clause, most specific first.
_RELATION_PATTERNS = (
    (_AWAY_WORDS, "AWAY_FROM"),
    (_BESIDE_WORDS, "BESIDE"),
    (_OPPOSITE_WORDS, "OPPOSITE"),
    (_FACING_WORDS, "FACING"),
    (_NEAR_WORDS, "NEAR"),
)
_WALL_WORDS = r"against (?:the |a )?(?:(north|south|east|west) )?wall"
_STYLE_WORDS = ("modern", "minimalist", "cozy", "rustic", "industrial", "classic", "scandinavian")
_NAMES = sorted(
    {n for e in CATALOG.values() for n in (e.category.replace("_", " "), e.category, *e.synonyms)},
    key=len,
    reverse=True,
)
_NAME_RE = re.compile(r"\b(" + "|".join(re.escape(n) for n in _NAMES) + r")s?\b")
_OPENING_RE = re.compile(r"\b(window|door)s?\b")


class MockProvider:
    """Rule-based text -> scene-spec JSON. Deterministic stand-in for an LLM.

    It cannot see images: any reference image is ignored (``supports_vision`` is False).
    """

    name = "mock"
    supports_vision = False

    def generate_json(self, system: str, prompt: str, images: Sequence[ImageInput] = ()) -> str:
        return json.dumps(self.parse(prompt))

    # Mentions are (position, kind, value) where kind is "object" or "opening".
    @staticmethod
    def _mentions(text: str) -> list[tuple[int, str, str]]:
        found: list[tuple[int, str, str]] = []
        taken: list[tuple[int, int]] = []
        for m in _NAME_RE.finditer(text):
            category = normalize_category(m.group(1))
            if category:
                found.append((m.start(), "object", category))
                taken.append((m.start(), m.end()))
        for m in _OPENING_RE.finditer(text):
            if not any(s <= m.start() < e for s, e in taken):
                found.append((m.start(), "opening", m.group(1)))
        return sorted(found)

    @staticmethod
    def _quantity(text: str, pos: int) -> int:
        words = re.findall(r"[a-z0-9]+", text[max(0, pos - 14) : pos])
        for word in reversed(words[-2:]):
            if word.isdigit():
                return max(1, min(int(word), 4))
            if word in _NUMBER_WORDS:
                return _NUMBER_WORDS[word]
        return 1

    def parse(self, prompt: str) -> dict[str, Any]:
        text = prompt.lower()
        # An explicit "bedroom" wins: "a bedroom with a study desk" is still a bedroom.
        if re.search(r"\bbed ?rooms?\b", text):
            room_type = "bedroom"
        elif re.search(r"living|lounge|sitting", text):
            room_type = "living_room"
        elif re.search(r"office|study|workspace", text):
            room_type = "office"
        else:
            room_type = "bedroom"

        mentions = self._mentions(text)
        quantities: dict[str, int] = {}
        for pos, kind, value in mentions:
            if kind == "object":
                quantities[value] = max(quantities.get(value, 0), self._quantity(text, pos))

        constraints: list[dict[str, Any]] = []
        last_subject: str | None = None
        spans: list[tuple[int, int]] = []
        start = 0
        for sep in re.finditer(r"[.;,]|\bbut\b", text):
            spans.append((start, sep.start()))
            start = sep.end()
        spans.append((start, len(text)))

        for lo, hi in spans:
            clause = text[lo:hi]
            local = [(p - lo, k, v) for p, k, v in mentions if lo <= p < hi]
            clause_objects = [m for m in local if m[1] == "object"]
            clause_subject: str | None = None

            for pattern, ctype in _RELATION_PATTERNS:
                for m in re.finditer(pattern, clause):
                    subject = _subject_before(clause_objects, m.start(), last_subject)
                    target = _target_after(local, m.end(), subject) if subject else None
                    if subject and target:
                        # "next to the window" is proximity, not side-by-side furniture
                        kind = (
                            "NEAR" if ctype == "BESIDE" and target in ("window", "door") else ctype
                        )
                        constraints.append({"type": kind, "subject": subject, "target": target})
                        clause_subject = subject
            for m in re.finditer(_ON_WORDS, clause):
                # "lamp on the nightstand": the supporter must follow immediately, and only
                # objects that can rest on furniture take ON (so "bed on the north wall" doesn't).
                subject = _subject_before(clause_objects, m.start(), last_subject)
                nxt = [o for o in clause_objects if o[0] == m.end()]
                if subject and nxt and get_entry(subject).is_supported:
                    supporter = nxt[0][2]
                    constraints.append({"type": "ON", "subject": subject, "target": supporter})
                    clause_subject = subject
                    if re.search(r"\b(?:each|every|both)\b", m.group(0)):  # "a lamp on each"
                        quantities[subject] = max(
                            quantities.get(subject, 1), quantities.get(supporter, 1)
                        )
            for m in re.finditer(_WALL_WORDS, clause):
                subject = _subject_before(clause_objects, m.start(), last_subject)
                if subject:
                    entry: dict[str, Any] = {"type": "AGAINST_WALL", "subject": subject}
                    if m.group(1):
                        entry["wall"] = m.group(1)
                    constraints.append(entry)
                    clause_subject = subject
            if clause_subject:
                last_subject = clause_subject
            elif clause_objects:
                last_subject = clause_objects[-1][2]

        if re.search(r"(enough|plenty of|sufficient) (space|room)|clearance|move around", text):
            for category in ("bed", "wardrobe", "desk"):
                if category in quantities:
                    constraints.append({"type": "CLEARANCE", "subject": category, "distance": 0.8})

        style = next((w for w in _STYLE_WORDS if w in text), None)
        objects = [{"category": c, "quantity": q} for c, q in quantities.items()]
        return {
            "room_type": room_type,
            "objects": objects,
            "constraints": _dedupe(constraints),
            "style": style,
        }


Mention = tuple[int, str, str]


def _subject_before(objects: list[Mention], pos: int, fallback: str | None) -> str | None:
    """Last object mentioned before ``pos`` in the clause; a pronoun falls back to ``fallback``."""
    before = [m for m in objects if m[0] < pos]
    return before[-1][2] if before else fallback


def _target_after(mentions: list[Mention], pos: int, subject: str) -> str | None:
    after = [m for m in mentions if m[0] >= pos and m[2] != subject]
    return after[0][2] if after else None


def _dedupe(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for item in items:
        key = json.dumps(item, sort_keys=True)
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def build_provider(settings: Settings) -> LLMProvider:
    if settings.llm_provider == "gemini":
        if not settings.gemini_api_key:
            raise RuntimeError("LLM_PROVIDER=gemini requires GEMINI_API_KEY")
        return GeminiProvider(settings.gemini_api_key, settings.gemini_model)
    return MockProvider()
