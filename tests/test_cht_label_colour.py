"""CHT keeps text colours as inline ``<span style="color: …">``; ODK drops them
(feature/20261218-cht-label-colour.md)."""

from types import SimpleNamespace

from tricc_oo.serializers.xls_form import SURVEY_MAP, display_colour, get_xfrom_trad
from tricc_oo.strategies.output.xls_form import XLSFormStrategy
from tricc_oo.strategies.output.xlsform_cht import XLSFormCHTStrategy
from tricc_oo.text import from_html
from tricc_oo.text.model import TriccText
from tricc_oo.text.render import to_markdown
from tricc_oo.visitors.text_injection import serialize_injection_for_js_text

RED_BOLD = '<span style="color:red"><b>Danger ${x}</b></span>'
CHT_RED_BOLD = '<span style="color: red">**Danger ${x}**</span>'


def _doc(html):
    return from_html(html)


def _name(name):
    return "${" + name + "}"


class TestRender:
    def test_colour_around_text_and_reference(self):
        doc = _doc('Call <span style="color:#34A853">now, ${name}</span> please')
        assert to_markdown(doc, _name, colour=True) == 'Call <span style="color: #34A853">now, ${name}</span> please'

    def test_bold_inside_colour(self):
        assert to_markdown(_doc(RED_BOLD), _name, colour=True) == CHT_RED_BOLD

    def test_colour_and_bold_on_part_of_a_run(self):
        doc = _doc('<b>Stop <span style="color:red">now</span></b>')
        assert to_markdown(doc, _name, colour=True) == '**Stop <span style="color: red">now</span>**'

    def test_spaces_stay_outside_the_span(self):
        doc = _doc('a<span style="color:red"> b </span>c')
        assert to_markdown(doc, _name, colour=True) == 'a <span style="color: red">b</span> c'

    def test_two_colours(self):
        doc = _doc('<span style="color:red">a</span><span style="color:blue">b</span>')
        out = to_markdown(doc, _name, colour=True)
        assert out == '<span style="color: red">a</span><span style="color: blue">b</span>'

    def test_without_colour_unchanged(self):
        assert to_markdown(_doc(RED_BOLD), _name) == "**Danger ${x}**"


class TestSerialize:
    def test_odk_drops_colour(self):
        text = TriccText.from_doc(_doc(RED_BOLD))
        assert serialize_injection_for_js_text(text) == "**Danger ${x}**"

    def test_cht_keeps_colour(self):
        text = TriccText.from_doc(_doc(RED_BOLD))
        assert serialize_injection_for_js_text(text, colour=True) == CHT_RED_BOLD


class TestStrategy:
    def test_flag(self):
        assert XLSFormCHTStrategy.display_text_colour is True
        assert not getattr(XLSFormStrategy, "display_text_colour", False)

    def test_display_colour(self):
        assert display_colour(SimpleNamespace(display_text_colour=True)) is True
        assert display_colour(SimpleNamespace()) is False

    def test_note_label_per_strategy(self):
        from tricc_oo.models.tricc import TriccNodeNote

        label = TriccText.from_doc(_doc(RED_BOLD))
        note = TriccNodeNote(id="n1", name="warn_n", label=label, activity=None, group=None)
        cht = SimpleNamespace(display_text_colour=True)
        odk = SimpleNamespace()
        assert get_xfrom_trad(cht, note, "label", SURVEY_MAP) == CHT_RED_BOLD
        assert get_xfrom_trad(odk, note, "label", SURVEY_MAP) == "**Danger ${x}**"


class TestHelp:
    def test_cht_help_keeps_colour(self):
        from tricc_oo.serializers.xls_form import extract_help_title

        text = TriccText.from_doc(_doc('<span style="color:red">Watch out</span> for this'))
        assert extract_help_title(text, colour=True) == (None, '<span style="color: red">Watch out</span> for this')
        assert extract_help_title(text) == (None, "Watch out for this")

    def test_cht_help_with_title_unchanged(self):
        from tricc_oo.serializers.xls_form import extract_help_title

        text = TriccText.from_doc(_doc('<b>[Why]</b> <span style="color:red">because</span>'))
        assert extract_help_title(text, colour=True) == extract_help_title(text)


class TestTranslation:
    def _concept(self):
        from fhir.resources.codesystem import CodeSystemConcept

        from tricc_oo.converters.datadictionnary import add_designation

        concept = CodeSystemConcept(code="warn_n", display="Danger")
        text = TriccText.from_doc(_doc('<span style="color:red"><b>Kotsi</b></span>'))
        add_designation(concept, "display", "ls", "**Kotsi**", doc=text)
        return concept

    def test_cht_translation_keeps_colour(self):
        from tricc_oo.serializers.xls_form_translations import _designation

        concept = self._concept()
        assert _designation(concept, "display", "ls", "en", colour=True) == '<span style="color: red">**Kotsi**</span>'

    def test_odk_translation_unchanged(self):
        from tricc_oo.serializers.xls_form_translations import _designation

        assert _designation(self._concept(), "display", "ls", "en") == "**Kotsi**"
