"""CHT HF rejects the age operators with NotImplementedError (issue #116, fix/cht-hf-age-handlers)."""

import pytest

from tricc_oo.models.base import TriccOperation, TriccOperator
from tricc_oo.strategies.output.xlsform_cht import XLSFormCHTStrategy
from tricc_oo.strategies.output.xlsform_cht_hf import XLSFormCHTHFStrategy

AGE_OPERATORS = [TriccOperator.AGE_DAY, TriccOperator.AGE_MONTH, TriccOperator.AGE_YEAR]


@pytest.mark.parametrize("operator", AGE_OPERATORS)
def test_cht_hf_age_operator_is_not_supported(operator):
    strategy = XLSFormCHTHFStrategy.__new__(XLSFormCHTHFStrategy)
    with pytest.raises(NotImplementedError, match="XLSFormCHTHFStrategy"):
        strategy.get_tricc_operation_expression(TriccOperation(operator))


@pytest.mark.parametrize("operator", AGE_OPERATORS)
def test_cht_still_writes_age_operator(operator):
    # CHT reads the contact's date of birth (fix/20261217-cht-age-from-contact.md)
    strategy = XLSFormCHTStrategy.__new__(XLSFormCHTStrategy)
    assert "${patient_dob}" in strategy.get_tricc_operation_expression(TriccOperation(operator))


def test_cdss_has_qualifier_is_not_supported():
    """Same signature defect in XLSFormCDSSStrategy.tricc_operation_has_qualifier."""
    from tricc_oo.strategies.output.xlsform_cdss import XLSFormCDSSStrategy

    strategy = XLSFormCDSSStrategy.__new__(XLSFormCDSSStrategy)
    with pytest.raises(NotImplementedError):
        strategy.get_tricc_operation_expression(TriccOperation(TriccOperator.HAS_QUALIFIER))
