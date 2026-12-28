library Logic version '1.0.0'

/*
 * @retrieval.context: facility
 * @retrieval.reads: malaria_risk
 */
define "#malaria_risk":
  GetFacilityValue('malaria_risk')

/*
 * @retrieval.context: facility
 * @retrieval.reads: oximeter
 */
define "#oximeter":
  GetFacilityValue('oximeter')

/*
 * @retrieval.context: facility
 * @retrieval.reads: district
 */
define "#district":
  GetFacilityValue('district')
