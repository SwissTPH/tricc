"""SingletonLangClass: message lookup and the .po catalogue it fills."""
import gettext

import pytest
from polib import POFile

from tricc_oo.models.lang import SingletonLangClass


class FakeTranslations(gettext.NullTranslations):
    def __init__(self, table):
        super().__init__()
        self.table = table

    def gettext(self, message):
        return self.table.get(message, message)


@pytest.fixture
def langs(monkeypatch):
    instance = SingletonLangClass()
    # the singleton keeps its state on the instance: isolate each test and restore it afterwards
    monkeypatch.setattr(instance, "languages", None)
    monkeypatch.setattr(instance, "entries", [])
    monkeypatch.setattr(instance, "po_file", POFile())
    return instance


def test_it_is_a_singleton():
    assert SingletonLangClass() is SingletonLangClass()


def test_second_call_keeps_po_file():
    """#122: a second ``SingletonLangClass()`` must not empty the catalogue."""
    first = SingletonLangClass()
    msgid = "issue-122 regression message"
    first.get_trads(msgid)
    assert msgid in [e.msgid for e in first.po_file]

    second = SingletonLangClass()

    assert second is first
    assert msgid in [e.msgid for e in second.po_file]


def test_message_seen_before_a_second_call_is_still_written():
    """#122: the seen-message list and the catalogue stay in step across calls."""
    msgid = "issue-122 seen once"
    SingletonLangClass().get_trads(msgid)
    lang = SingletonLangClass()
    lang.get_trads(msgid)
    assert msgid in [e.msgid for e in lang.po_file]


def test_without_languages_the_text_is_returned_stripped(langs):
    assert langs.get_trads("  hello ") == "hello"
    assert langs.get_trads("hello", force_dict=True) == {"default": "hello"}


def test_a_dict_message_is_returned_as_is_when_forced_else_first_or_requested(langs):
    message = {"en": "yes", "fr": "oui"}
    assert langs.get_trads(message, force_dict=True) is message
    assert langs.get_trads(message) == "yes"
    assert langs.get_trads(message, trad="fr") == "oui"
    assert langs.get_trads(message, trad="de") == "yes"  # unknown language: the first one


def test_empty_message_without_a_requested_language(langs):
    assert langs.get_trads("") == ""
    assert langs.get_trads("", force_dict=True) == {"default": ""}


def test_with_languages_every_one_is_translated(langs):
    langs.add_trad("fr", FakeTranslations({"yes": "oui"}))
    langs.add_trad("en", FakeTranslations({}))
    assert langs.get_trads("yes") == {"fr": "oui", "en": "yes"}
    assert langs.get_trads("yes", trad="fr") == "oui"
    assert langs.get_trads("", trad="fr") == ""


def test_each_message_enters_the_catalogue_once(langs):
    langs.get_trads("one")
    langs.get_trads("one")
    langs.get_trads(" one ")
    langs.get_trads("two")
    assert sorted(e.msgid for e in langs.po_file) == ["one", "two"]


def test_to_po_file_writes_the_catalogue(langs, tmp_path):
    langs.get_trads("hello")
    path = tmp_path / "out.po"
    langs.to_po_file(str(path))
    assert 'msgid "hello"' in path.read_text()


def test_column_map(langs):
    assert langs.get_trads_map("label") == {"label": "label"}
    langs.add_trad("fr", FakeTranslations({}))
    assert langs.get_trads_map("label") == {"label::fr": "label[fr]"}
