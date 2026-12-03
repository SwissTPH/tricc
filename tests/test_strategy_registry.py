"""Strategy registry: decorators, lookup by name or class, listing, and the errors."""
import logging

import pytest

from tricc_oo.strategies import registry  # importing the package registers the built-ins
from tricc_oo.strategies.input.base_input_strategy import BaseInputStrategy
from tricc_oo.strategies.output.base_output_strategy import BaseOutPutStrategy


@pytest.fixture(autouse=True)
def isolated_registries(monkeypatch):
    for attr in ("INPUT_STRATEGIES", "OUTPUT_STRATEGIES", "TEST_STRATEGIES"):
        monkeypatch.setattr(registry, attr, dict(getattr(registry, attr)))


KINDS = [
    ("input", registry.register_input_strategy, registry.get_input_strategy, registry.list_input_strategies),
    ("output", registry.register_output_strategy, registry.get_output_strategy, registry.list_output_strategies),
    ("test", registry.register_test_strategy, registry.get_test_strategy, registry.list_test_strategies),
]


@pytest.mark.parametrize("kind, register, get, listing", KINDS)
class TestEachKind:
    def test_registration_by_name_and_by_class_name(self, kind, register, get, listing):
        @register("Named")
        class Impl:
            pass

        assert get("Named") is Impl
        assert get("Impl") is Impl  # the class name is registered too
        assert get(Impl) is Impl  # a class passes through, registered or not

    def test_an_unregistered_class_passes_through(self, kind, register, get, listing):
        class Other:
            pass

        assert get(Other) is Other

    def test_unknown_name_lists_the_available_ones(self, kind, register, get, listing):
        @register("Known")
        class Impl:
            pass

        with pytest.raises(ValueError, match=f"Unknown {kind} strategy 'Nope'.*Known"):
            get("Nope")

    def test_non_string_non_class_is_a_type_error(self, kind, register, get, listing):
        with pytest.raises(TypeError, match="string name or a strategy class"):
            get(42)

    def test_overwriting_a_name_warns_and_replaces(self, kind, register, get, listing, caplog):
        @register("Same")
        class First:
            pass

        with caplog.at_level(logging.WARNING, logger="default"):
            @register("Same")
            class Second:
                pass

        assert get("Same") is Second
        assert "already registered" in caplog.text

    def test_registering_the_same_class_twice_is_silent(self, kind, register, get, listing, caplog):
        class Impl:
            pass

        register("Twice")(Impl)
        with caplog.at_level(logging.WARNING, logger="default"):
            register("Twice")(Impl)
        assert "already registered" not in caplog.text

    def test_listing_is_a_copy(self, kind, register, get, listing):
        @register("Listed")
        class Impl:
            pass

        snapshot = listing()
        assert snapshot["Listed"] is Impl
        snapshot.clear()
        assert get("Listed") is Impl


def test_builtin_strategies_are_registered_by_importing_the_package():
    import tricc_oo.strategies  # noqa: F401

    assert registry.get_input_strategy("YamlStrategy").__name__ == "YamlStrategy"
    assert registry.get_input_strategy("DrawioStrategy").__name__ == "DrawioStrategy"
    chain = [c.__name__ for c in registry.get_output_strategy("XLSFormCHTHFStrategy").__mro__]
    assert chain[:4] == ["XLSFormCHTHFStrategy", "XLSFormCHTStrategy", "XLSFormCDSSStrategy", "XLSFormStrategy"]


def test_input_extensions_follow_the_strategy_attribute():
    class WithExt:
        file_extensions = (".a", ".b")

    class Without:
        pass

    registry.register_input_strategy("WithExt")(WithExt)
    registry.register_input_strategy("Without")(Without)
    assert registry.input_extensions("WithExt") == (".a", ".b")
    assert registry.input_extensions("Without") == ()
    assert {".a", ".b"} <= set(registry.all_input_extensions())


# ---------------------------------------------------------------- classes only (#118)


@pytest.mark.parametrize("name,value", sorted(registry.list_output_strategies().items()))
def test_every_output_strategy_is_a_strategy_class(name, value):
    assert isinstance(value, type) and issubclass(value, BaseOutPutStrategy), name


@pytest.mark.parametrize("name,value", sorted(registry.list_input_strategies().items()))
def test_every_input_strategy_is_a_strategy_class(name, value):
    assert isinstance(value, type) and issubclass(value, BaseInputStrategy), name


def test_abstract_base_and_helpers_are_not_registered():
    assert "_wrapped" not in registry.list_output_strategies()
    with pytest.raises(ValueError):
        registry.get_output_strategy("BaseOutPutStrategy")


@pytest.mark.parametrize("kind, register, get, listing", KINDS)
def test_registering_a_function_is_refused(kind, register, get, listing):
    with pytest.raises(TypeError, match="NotAStrategy"):
        @register("NotAStrategy")
        def helper():
            return None
    assert "NotAStrategy" not in listing()
