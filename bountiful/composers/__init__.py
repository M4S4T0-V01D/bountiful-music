"""The composer interface and registry.

A composer turns (style, seed, title) into a Song IR document (bountiful.core.ir). The composers share this interface
and the production pipeline behind it; each keeps its own creative algorithm. A composer only composes: rendering,
mixing and mastering read the IR afterwards.

    from bountiful import composers
    song = composers.get("seeded").compose("skyport", seed=5)

A composer may only return songs that its own algorithm made. If a style is unknown or the composer cannot run, it
raises an error; it never falls back to another composer or engine.
"""
from __future__ import annotations

from typing import Protocol, runtime_checkable


class ComposerError(RuntimeError):
    """The composer could not make the song (unknown style, the generator failed, or its output was invalid)."""


@runtime_checkable
class Composer(Protocol):
    identity: str          # the registry name, also written to song["origin"]["composer"]
    description: str

    def styles(self) -> list[str]:
        """the styles this composer can compose"""

    def compose(self, style: str, seed: int | None = None, title: str | None = None, **options) -> dict:
        """A Song IR document. The same (style, seed, options) always gives the same song; seed None is the
        style's reference song where it has one. A title only names the song, it never changes the music."""


_REGISTRY: dict[str, Composer] = {}


def register(composer: Composer) -> Composer:
    if not isinstance(composer, Composer):
        raise TypeError(f"{composer!r} does not implement the Composer interface")
    if composer.identity in _REGISTRY and _REGISTRY[composer.identity] is not composer:
        raise ValueError(f"a composer named {composer.identity!r} is already registered")
    _REGISTRY[composer.identity] = composer
    return composer


def get(identity: str) -> Composer:
    _load_builtin()
    try:
        return _REGISTRY[identity]
    except KeyError:
        raise ComposerError(f"no composer named {identity!r} (have: {', '.join(sorted(_REGISTRY))})") from None


def available() -> dict[str, Composer]:
    _load_builtin()
    return dict(_REGISTRY)


def _load_builtin() -> None:
    # imported on first use, so importing the package stays cheap
    from . import abundant, electronium, seeded  # noqa: F401
