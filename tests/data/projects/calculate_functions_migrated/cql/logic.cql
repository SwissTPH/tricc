library Logic version '1.0.0'

/*
 * @retrieval.context: history
 * @retrieval.function: Latest
 * @retrieval.reads: http://example.org/fhir/CodeSystem/demo|weight
 * @retrieval.period: P30D
 */
define "#prev_weight":
  ValueAsDecimal(GetHistoryObservationValueSince('weight', Now() - 30 days, 1, null))

/*
 * @retrieval.context: patient
 * @retrieval.function: AgeInYears
 */
define "#age_years":
  AgeInYears

/*
 * @retrieval.context: custom
 * @retrieval.reads: http://example.org/fhir/CodeSystem/demo|weight
 * @retrieval.cql: Helper.ValueAsDecimal(Helper.GetObservationValue({{code}}))
 * @retrieval.xlsform: ''
 */
define "#last_weight":
  Helper.ValueAsDecimal(Helper.GetObservationValue("weight"))
