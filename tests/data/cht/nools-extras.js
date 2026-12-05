//const moment = require('moment');
/* eslint-disable */
const today = getDateMS(Date.now());
const MS_IN_DAY = 24 * 60 * 60 * 1000;
const MAX_DAYS_IN_PREGNANCY = 42 * 7;  // 42 weeks = 294 days

function isAlive(contact) {
  return contact && contact.contact && !contact.contact.date_of_death;
}

const getField = (report, fieldPath) => ['fields', ...(fieldPath || '').split('.')]
  .reduce((prev, fieldName) => {
    if (prev === undefined) { return undefined; }
    return prev[fieldName];
  }, report);

const getPathDots = function(report, fieldPath){
    // Ensure inputs are valid
    if (!report || typeof fieldPath !== 'string') return undefined;

    // Split the fieldPath on dots and prepend 'fields'
    const split = ['fields', ...(fieldPath || '').split('.')];

    // Find the breakpoint where 'CHE' or 'ALM' appears
    let breakpoint = 0;
    split.some((value, key) => {
        if (value === 'CHE' || value === 'ALM') {
            breakpoint = key;
            return breakpoint;
        } else if (breakpoint === 0) {
            // Only reset to 0 if we haven't found CHE/ALM yet
            breakpoint = 0;
        }
    });
    //console.log(breakpoint)
    // Use reduce to traverse the object
    return split.reduce((prev, fieldName) => {
        if (prev === undefined) return undefined;

        // If we hit the breakpoint and it's not the last part,
        // group everything after it as a single key
        const remainingKey = split.slice(breakpoint).join('.'); // e.g., 'CHE.B12S1.DE19.0'
        console.log(prev[remainingKey])
        console.log(prev)
        return prev[remainingKey];
    }, report);
};
function isFormArraySubmittedInWindow(reports, formArray, start, end, count) {
  let found = false;
  let reportCount = 0;
  reports.forEach(function (report) {
    if (formArray.includes(report.form)) {
      if (report.reported_date >= start && report.reported_date <= end) {
        found = true;
        if (count) {
          reportCount++;
        }
      }
    }
  });

  if (count) { return reportCount >= count; }
  return found;
}


function isFormArraySubmittedInWindowExcludingThisReport(reports, formArray, start, end, exReport, count) {
  let found = false;
  let reportCount = 0;
  reports.forEach(function (report) {
    if (formArray.includes(report.form)) {
      if (report.reported_date >= start && report.reported_date <= end && report._id !== exReport._id) {
        found = true;
        if (count) {
          reportCount++;
        }
      }
    }
  });
  if (count) { return reportCount >= count; }
  else { return found; }
}


function getMostRecentReport(reports, form) {
  let result;
  reports.forEach(function (report) {
    if (form.includes(report.form) &&
      !report.deleted &&
      (!result || report.reported_date > result.reported_date)) {
      result = report;
    }
  });
  return result;
}

function countReportsSubmittedInWindow(reports, form, start, end, condition) {
  let reportsFound = 0;
  reports.forEach(function (report) {
    if (form.includes(report.form)) {
      if (report.reported_date >= start && report.reported_date <= end) {
        if (!condition || condition(report)) {
          reportsFound++;
        }
      }
    }
  });
  return reportsFound;
}

function getReportsSubmittedInWindow(reports, form, start, end, condition) {
  const reportsFound = [];
  reports.forEach(function (report) {
    if (form.includes(report.form)) {
      if (report.reported_date >= start && report.reported_date <= end) {
        if (!condition || condition(report)) {
          reportsFound.push(report);
        }
      }
    }
  });
  return reportsFound;
}


function getDateISOLocal(s) {
  if (!s) { return new Date(); }
  const b = s.split(/\D/);
  const d = new Date(b[0], b[1] - 1, b[2]);
  if (isValidDate(d)) { return d; }
  return new Date();
}

function getTimeForMidnight(d) {
  const date = new Date(d);
  date.setHours(0);
  date.setMinutes(0);
  date.setSeconds(0);
  date.setMilliseconds(0);
  return date;
}

function getDateMS(d) {
  if (typeof d === 'string') {
    if (d === '') { return null; }
    d = getDateISOLocal(d);
  }
  return getTimeForMidnight(d).getTime();
}

function isValidDate(d) {
  return d instanceof Date && !isNaN(d);
}

function addDays(date, days) {
  const result = getTimeForMidnight(new Date(date));
  result.setDate(result.getDate() + days);
  return result;
}

const getNewestReport = function (reports, forms) {
  let result;
  reports.forEach(function (report) {
    if (!forms.includes(report.form)) { return; }
    if (!result || report.reported_date > result.reported_date) {
      result = report;
    }
  });
  return result;
};

function getConditionValue(contact, report, condition){
  if(getField(report, condition)){
    const condition_value = getField(report, condition).valueOf();
    return parseInt(condition_value);
  }
}

function hasCondition(contact, report, condition) {
  if (getField(report, condition)){
    const has_condition = getField(report, condition).valueOf();
    return has_condition ==='1' || has_condition.toLowerCase() ==='yes';
  }else {return false;}
}



module.exports = {
  today,
  MS_IN_DAY,
  MAX_DAYS_IN_PREGNANCY,
  addDays,
  isAlive,
  getTimeForMidnight,
  isFormArraySubmittedInWindow,
  isFormArraySubmittedInWindowExcludingThisReport,
  getDateMS,
  getDateISOLocal,
  getMostRecentReport,
  getReportsSubmittedInWindow,
  countReportsSubmittedInWindow,
  getNewestReport,
  getField,
  getPathDots,
  getConditionValue,
  hasCondition
};