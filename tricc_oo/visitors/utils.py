PROCESSES = [
    "triage",
    "emergency-care",
    "registration",
    "history-and-physical",
    "local-urgent-care",
    "acute-tertiary-care",
    "diagnostic-testing",
    "determine-diagnosis",
    "provide-counseling",
    "dispense-medications",
    "monitor-and-follow-up-of-patient",
    "alerts-reminders-education",
    "discharge-referral-of-patient",
    "charge-for-service",
    "record-and-report",
]

# Canonical cpg-common-process ordering: first process = 10, each subsequent += 10.
# Comparable across different exported PlanDefinitions (see
# feature/20260812-intervention-order-and-dedup.md) — process names not in PROCESSES
# get the next free slot after the highest known order, assigned in discovery order
# by the caller (see OpenSRPStrategy.generate_intervention_plandefinition).
PROCESS_ORDER = {name: (i + 1) * 10 for i, name in enumerate(PROCESSES)}

# Order an End without process (or ``pause``) sends to: after every process, custom ones included
# (feature/20261210-fhir-session-cql-and-intervention-skip.md).
END_OF_INTERVENTION_ORDER = 1000


def process_order(process, assigned: dict) -> int:
    """Canonical order of ``process`` (10, 20, 30… by ``PROCESSES`` rank).

    A process not in ``PROCESSES`` gets the next free slot after the highest known order,
    assigned in discovery order and cached in ``assigned``, so one export gives a process the
    same order everywhere (PlanDefinition, End values, gates).
    """
    order = PROCESS_ORDER.get(process)
    if order is not None:
        return order
    if process not in assigned:
        taken = set(PROCESS_ORDER.values()) | set(assigned.values())
        next_order = max(PROCESS_ORDER.values()) + 10
        while next_order in taken:
            next_order += 10
        assigned[process] = next_order
    return assigned[process]
