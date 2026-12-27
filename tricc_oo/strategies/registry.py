"""
Lightweight strategy registry for TRICC input and output strategies.

This module provides a simple, explicit registration mechanism for strategies
instead of relying on fragile globals() lookups.

Usage:

    from tricc_oo.strategies.registry import (
        register_input_strategy,
        register_output_strategy,
        get_input_strategy,
        get_output_strategy,
    )

    @register_input_strategy("MyCoolStrategy")
    class MyCoolStrategy(BaseInputStrategy):
        ...

    strategy_cls = get_input_strategy("MyCoolStrategy")
    # or pass the class directly (useful in tests / advanced usage)
    strategy_cls = get_input_strategy(MyCoolStrategy)
"""

from __future__ import annotations

import logging
from typing import Dict, Tuple, Type, Union, overload

logger = logging.getLogger("default")

# ---------------------------------------------------------------------------
# Registries
# ---------------------------------------------------------------------------

# Maps registered name -> strategy class
INPUT_STRATEGIES: Dict[str, Type] = {}
OUTPUT_STRATEGIES: Dict[str, Type] = {}
#: Test strategies run *after* an output strategy has produced its artifacts and
#: emit additional, non-deployable material derived from the same build (test
#: specifications, coverage manifests, ...). They never alter the deployable
#: output, which is what makes "test exactly what you deploy" hold.
TEST_STRATEGIES: Dict[str, Type] = {}


# ---------------------------------------------------------------------------
# Decorators
# ---------------------------------------------------------------------------

def _require_class(kind: str, name: str, cls: object) -> None:
    """Refuse anything but a class: a decorator left above a helper function must fail at import."""
    if not isinstance(cls, type):
        raise TypeError(f"{kind} strategy '{name}' must be a class, got {cls!r}")


def register_input_strategy(name: str):
    """
    Decorator to register an input strategy under a stable name.

    Example:
        @register_input_strategy("YamlStrategy")
        class YamlStrategy(BaseInputStrategy):
            ...
    """
    def decorator(cls: Type) -> Type:
        _require_class("Input", name, cls)
        if name in INPUT_STRATEGIES and INPUT_STRATEGIES[name] is not cls:
            logger.warning(
                f"Input strategy name '{name}' is already registered to "
                f"{INPUT_STRATEGIES[name]}. Overwriting with {cls}."
            )
        INPUT_STRATEGIES[name] = cls
        # Also allow lookup by the class itself (for direct usage)
        INPUT_STRATEGIES.setdefault(cls.__name__, cls)
        return cls

    return decorator


def register_output_strategy(name: str):
    """
    Decorator to register an output strategy under a stable name.

    Example:
        @register_output_strategy("OpenSRPStrategy")
        class OpenSRPStrategy(FHIRStrategy):
            ...
    """
    def decorator(cls: Type) -> Type:
        _require_class("Output", name, cls)
        if name in OUTPUT_STRATEGIES and OUTPUT_STRATEGIES[name] is not cls:
            logger.warning(
                f"Output strategy name '{name}' is already registered to "
                f"{OUTPUT_STRATEGIES[name]}. Overwriting with {cls}."
            )
        OUTPUT_STRATEGIES[name] = cls
        OUTPUT_STRATEGIES.setdefault(cls.__name__, cls)
        if "capabilities" not in vars(cls):
            logger.warning(undeclared_output_message(name))
        return cls

    return decorator


def undeclared_output_message(name: str) -> str:
    """The warning for an output strategy registered without ``capabilities`` of its own
    (feature/20261226-statements-from-code.md, 2026-12-27: statements come from the code only)."""
    return (
        f"W_OUTPUT_NO_CAPABILITIES: output strategy '{name}' declares no `capabilities` of its own: no capability "
        "statement is generated or resolved for it (HasCapability() is unresolved without a project statement, "
        "OutputStrategy() is its name). Declare `capabilities = Capabilities(...)` on the class "
        "(tricc_oo/strategies/output/capabilities.py)."
    )


def register_test_strategy(name: str):
    """
    Decorator to register a test strategy under a stable name.

    A test strategy runs after the output strategy and receives it, so it can
    read the artifacts and intermediate frames that build produced.

    Example:
        @register_test_strategy("TestSpecStrategy")
        class TestSpecStrategy(BaseTestStrategy):
            ...
    """
    def decorator(cls: Type) -> Type:
        _require_class("Test", name, cls)
        if name in TEST_STRATEGIES and TEST_STRATEGIES[name] is not cls:
            logger.warning(
                f"Test strategy name '{name}' is already registered to "
                f"{TEST_STRATEGIES[name]}. Overwriting with {cls}."
            )
        TEST_STRATEGIES[name] = cls
        TEST_STRATEGIES.setdefault(cls.__name__, cls)
        return cls

    return decorator


# ---------------------------------------------------------------------------
# Lookup functions (with direct class passthrough)
# ---------------------------------------------------------------------------


def _load_plugins() -> None:
    """Plugins register before the first lookup (``tricc_oo.plugins``, source-resolvers §1)."""
    from tricc_oo.plugins import load_plugins

    load_plugins()


@overload
def get_input_strategy(name_or_cls: str) -> Type: ...
@overload
def get_input_strategy(name_or_cls: Type) -> Type: ...


def get_input_strategy(name_or_cls: Union[str, Type]) -> Type:
    """
    Resolve an input strategy by registered name or by passing the class directly.

    This is the recommended way to obtain strategy classes throughout the codebase
    and in the CLI.
    """
    _load_plugins()
    if isinstance(name_or_cls, type):
        # Direct class usage (very useful for tests and programmatic calls)
        return name_or_cls

    if not isinstance(name_or_cls, str):
        raise TypeError(
            f"get_input_strategy expects a string name or a strategy class, "
            f"got {type(name_or_cls)}"
        )

    # Registered names and class names (``setdefault(cls.__name__, cls)`` at registration)
    if name_or_cls in INPUT_STRATEGIES:
        return INPUT_STRATEGIES[name_or_cls]

    available = sorted(set(INPUT_STRATEGIES.keys()))
    raise ValueError(
        f"Unknown input strategy '{name_or_cls}'. "
        f"Available strategies: {', '.join(available)}"
    )


def input_extensions(name_or_cls: Union[str, Type]) -> Tuple[str, ...]:
    """The file extensions an input strategy reads (its ``file_extensions``)."""
    return tuple(getattr(get_input_strategy(name_or_cls), "file_extensions", ()) or ())


def all_input_extensions() -> Tuple[str, ...]:
    """Every extension some registered input strategy reads, in registration order."""
    _load_plugins()
    seen: Dict[str, None] = {}
    for cls in INPUT_STRATEGIES.values():
        for ext in getattr(cls, "file_extensions", ()) or ():
            seen.setdefault(ext, None)
    return tuple(seen)


@overload
def get_output_strategy(name_or_cls: str) -> Type: ...
@overload
def get_output_strategy(name_or_cls: Type) -> Type: ...


def get_output_strategy(name_or_cls: Union[str, Type]) -> Type:
    """
    Resolve an output strategy by registered name or by passing the class directly.
    """
    _load_plugins()
    if isinstance(name_or_cls, type):
        return name_or_cls

    if not isinstance(name_or_cls, str):
        raise TypeError(
            f"get_output_strategy expects a string name or a strategy class, "
            f"got {type(name_or_cls)}"
        )

    if name_or_cls in OUTPUT_STRATEGIES:
        return OUTPUT_STRATEGIES[name_or_cls]

    available = sorted(set(OUTPUT_STRATEGIES.keys()))
    raise ValueError(
        f"Unknown output strategy '{name_or_cls}'. "
        f"Available strategies: {', '.join(available)}"
    )


def get_test_strategy(name_or_cls: Union[str, Type]) -> Type:
    """
    Resolve a test strategy by registered name or by passing the class directly.
    """
    _load_plugins()
    if isinstance(name_or_cls, type):
        return name_or_cls

    if not isinstance(name_or_cls, str):
        raise TypeError(
            f"get_test_strategy expects a string name or a strategy class, "
            f"got {type(name_or_cls)}"
        )

    if name_or_cls in TEST_STRATEGIES:
        return TEST_STRATEGIES[name_or_cls]

    available = sorted(set(TEST_STRATEGIES.keys()))
    raise ValueError(
        f"Unknown test strategy '{name_or_cls}'. "
        f"Available strategies: {', '.join(available) if available else '(none registered)'}"
    )


def list_test_strategies() -> Dict[str, Type]:
    """Return a copy of the registered test strategies."""
    return dict(TEST_STRATEGIES)


def list_input_strategies() -> Dict[str, Type]:
    """Return a copy of the registered input strategies (for help text, debugging, etc.)."""
    return dict(INPUT_STRATEGIES)


def list_output_strategies() -> Dict[str, Type]:
    """Return a copy of the registered output strategies."""
    return dict(OUTPUT_STRATEGIES)
