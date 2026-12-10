"""CQL reads of the visit's QuestionnaireResponses (Helper library).

feature/20261210-fhir-session-cql-and-intervention-skip.md: a CQL engine knows nothing of the
app's ``%session`` launch context, so the Helper reads the visit's completed responses itself,
through a related-context retrieve on the visit Encounter (``encounterid``):

- a plain ``[QuestionnaireResponse]`` returns nothing in Patient context on the app's engine (it
  takes ``author`` as the patient path); ``[VisitEncounter -> QuestionnaireResponse]`` searches
  ``encounter=``, which is indexed;
- the null guard is required: a related-context retrieve on a null context throws;
- CQL has no ``repeat()`` and ``Descendents()`` does not translate on FHIR types: the items are
  flattened to a fixed depth and matched on linkId (unique in a Questionnaire).

Checked on the app's engine (cql 3.12, cqf-fhir 3.8) by fhircore-bkm ``SessionAnswerCqlTest``.
"""

from __future__ import annotations

from typing import Dict, Iterable, Optional

# Questionnaire answer type -> CQL reading the FHIR answer value as that type
_ANSWER_VALUE_CAST = {
    "boolean": "(({v}) as FHIR.boolean).value",
    "integer": "(({v}) as FHIR.integer).value",
    "decimal": "(({v}) as FHIR.decimal).value",
    "date": "(({v}) as FHIR.date).value",
    "dateTime": "(({v}) as FHIR.dateTime).value",
    "string": "(({v}) as FHIR.string).value",
    "text": "(({v}) as FHIR.string).value",
    # a choice answer is compared with its option code
    "choice": "(({v}) as FHIR.Coding).code.value",
    "open-choice": "(({v}) as FHIR.Coding).code.value",
}

# Name of the Helper function returning the highest End value of the visit, or null
MAX_END_FUNCTION = "MaxEnd"
# Name of the Helper function: true when an End of the visit skips the forms of a process
SKIPPED_PROCESS_FUNCTION = "SkippedProcess"


def _cql_string(value: str) -> str:
    return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"


def cql_string_list(values: Iterable[str]) -> str:
    """``{ 'a', 'b' }``: a CQL list of string literals."""
    return "{ " + ", ".join(_cql_string(v) for v in values) + " }"


def cql_helper_session_block(
    end_link_ids: Optional[Iterable[str]] = None, process_orders: Optional[Dict[str, int]] = None
) -> str:
    """The Helper defines reading the visit's completed QuestionnaireResponses.

    Args:
        end_link_ids: linkIds of the End items of the project; when given, ``MaxEnd()`` returns
            the highest of their values in the visit's responses (null when none is reached).
        process_orders: {process: order} of the exported processes; with End items, adds
            ``SkippedProcess(process)``.

    Returns:
        CQL text to append to the Helper library.
    """
    block = """\
// ── Visit responses (feature/20261210-fhir-session-cql-and-intervention-skip.md) ──
// The visit Encounter as an instance (no retrieve): the context of a related-context
// retrieve, which searches QuestionnaireResponse?encounter=Encounter/<id> (indexed).
// A plain [QuestionnaireResponse] finds nothing in Patient context on the app's engine.
define "VisitEncounter":
  if encounterid is null then null
  else FHIR.Encounter { id: FHIR.id { value: encounterid } }

// Guarded: a related-context retrieve on a null context throws (first form of a visit).
define "SessionResponses":
  if "VisitEncounter" is null then List<FHIR.QuestionnaireResponse>{}
  else [VisitEncounter -> QuestionnaireResponse] R where R.status.value = 'completed'

// The app saves QuestionnaireResponse.questionnaire as 'Questionnaire/<id>'; a canonical URL
// ending in /<id> matches too.
define function FromQuestionnaire(R FHIR.QuestionnaireResponse, forms List<String>):
  exists (forms Q
    where R.questionnaire.value = Q
      or R.questionnaire.value = 'Questionnaire/' + Q
      or EndsWith(R.questionnaire.value, '/' + Q))

// No recursion in CQL: 6 group levels, and items nested under the answers of the first 3.
define function AllItems(R FHIR.QuestionnaireResponse):
  Flatten({
    R.item,
    R.item.item,
    R.item.item.item,
    R.item.item.item.item,
    R.item.item.item.item.item,
    R.item.item.item.item.item.item,
    R.item.answer.item,
    R.item.item.answer.item,
    R.item.item.item.answer.item
  })

// The answers to item itemId in the most recent (authored) visit response of the listed
// Questionnaires that answers it; empty when none does. itemId comes first: a generated Helper
// define reading it is named after it.
define function SessionAnswers(itemId String, forms List<String>):
  (First(
    ("SessionResponses" S where FromQuestionnaire(S, forms)) Resp
      let A: First((AllItems(Resp)) I where I.linkId.value = itemId and exists I.answer)
      where A is not null
      return all Tuple { authored: Resp.authored.value, answers: A.answer }
      sort by authored desc
  )).answers

// The first answer value to itemId in that response (a FHIR type), or null.
define function SessionAnswer(itemId String, forms List<String>):
  First(SessionAnswers(itemId, forms)).value

// The option codes answered to itemId in that response (a select_multiple).
define function SessionCodes(itemId String, forms List<String>):
  (SessionAnswers(itemId, forms)) A return (A.value as FHIR.Coding).code.value
"""
    ends = sorted(set(end_link_ids or ()))
    if ends:
        block += f"""
// End items hold the order of the process they send to when reached: the highest one of the
// visit skips the forms of the processes below it.
define "SessionEndValues":
  Flatten(("SessionResponses" Resp
    return ((AllItems(Resp)) I
      where I.linkId.value in {cql_string_list(ends)} and exists I.answer
      return (First(I.answer).value as FHIR.integer).value)))

define function {MAX_END_FUNCTION}():
  Max("SessionEndValues")
"""
        if process_orders:
            cases = "\n".join(
                f"    when {_cql_string(name)} then {int(order)}" for name, order in sorted(process_orders.items())
            )
            block += f"""
// The order of a process of this intervention (null for an unknown one).
define function ProcessOrder(process String):
  case process
{cases}
    else null
  end

// True when an End reached in the visit sends past this process: its form is not proposed.
define function {SKIPPED_PROCESS_FUNCTION}(process String):
  Coalesce({MAX_END_FUNCTION}() > ProcessOrder(process), false)
"""
    return block


def session_answer_cql(questionnaire_ids: Iterable[str], link_id: str, item_type: Optional[str]) -> str:
    """CQL value of ``link_id`` in the visit's responses to those Questionnaires, read as the
    Questionnaire item's answer type (``Helper.`` qualified, for a child library)."""
    ids = cql_string_list(questionnaire_ids)
    call = f"Helper.SessionAnswer({_cql_string(link_id)}, {ids})"
    cast = _ANSWER_VALUE_CAST.get(item_type or "string", _ANSWER_VALUE_CAST["string"])
    return cast.format(v=call)


def session_codes_cql(questionnaire_ids: Iterable[str], link_id: str) -> str:
    """CQL option codes (List<String>) answered to a select_multiple ``link_id`` in the visit."""
    return f"Helper.SessionCodes({_cql_string(link_id)}, {cql_string_list(questionnaire_ids)})"


def not_skipped_condition(process: str) -> str:
    """CQL: no End of the visit skips the forms of ``process``."""
    return f"not {SKIPPED_PROCESS_FUNCTION}({_cql_string(process)})"
