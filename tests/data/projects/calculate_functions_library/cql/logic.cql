library Logic version '1.0.0'

/*
 * @retrieval.context: history
 * @retrieval.function: Latest
 * @retrieval.reads: weight
 * @retrieval.period: P30D
 */
define "#prev_weight":
  ValueAsDecimal(First((("HistoryObservations") O where ObservationHasCode(O, 'weight') and (O.effective as FHIR.dateTime).value >= Now() - 30 days sort by (effective as FHIR.dateTime).value desc)).value)

/*
 * @retrieval.context: patient
 * @retrieval.function: AgeInYears
 */
define "#age_years":
  AgeInYears

/*
 * @retrieval.context: custom
 * @retrieval.reads: demo|weight
 * @retrieval.cql: Helper.ValueAsDecimal(Helper.GetObservationValue({{code}}))
 * @retrieval.xlsform: ''
 */
define "#last_weight":
  Helper.ValueAsDecimal(Helper.GetObservationValue("weight"))
