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

# Canonical cpg-common-process ordering, in hundreds: first process = 100, each subsequent += 100
# (feature/20261224-dmn-dispatch.md §2.1: the room between two CPG processes holds the custom
# processes of tricc.yaml ``processes:`` (+ 10 each) and the repeated segments of one process (+ 1)).
# Comparable across different exported PlanDefinitions (see
# feature/20260812-intervention-order-and-dedup.md) — process names neither in PROCESSES nor declared
# get the next free slot after the highest known order, assigned in discovery order
# by the caller (see OpenSRPStrategy.generate_intervention_plandefinition).
PROCESS_ORDER = {name: (i + 1) * 100 for i, name in enumerate(PROCESSES)}

#: a process name no segment may take: the root of the process chain
MAIN_PROCESS = "main"
#: the step between two custom processes declared after the same CPG process (or before triage)
CUSTOM_PROCESS_STEP = 10
#: custom processes after one CPG process (or before triage), at most: the next one would reach the
#: next CPG process's number
MAX_CUSTOM_PROCESSES = 9

# Order an End without process (or ``pause``) sends to: after every process, custom ones included
# (feature/20261210-fhir-session-cql-and-intervention-skip.md).
END_OF_INTERVENTION_ORDER = 10000


class TriccProcessError(ValueError):
    """A ``processes:`` declaration of tricc.yaml that cannot be numbered (``E_SEGMENT_PROCESS``)."""

    def __init__(self, reason: str, where: str = "tricc.yaml processes"):
        from tricc_oo.converters.lang_data import render_message

        self.code = "E_SEGMENT_PROCESS"
        self.message = render_message("E_SEGMENT_PROCESS", "export", where=where, reason=reason)
        super().__init__(f"{self.code}: {self.message}")


def custom_process_numbers(processes) -> dict:
    """The number of each custom process of tricc.yaml ``processes:`` (feature/20261224-dmn-dispatch.md §2.1).

    A custom process ``after`` CPG process X gets X's number + 10 x k (k = 1, 2, … in declaration
    order among the customs after X); one without ``after`` gets 0, 10, 20 … in declaration order.

    Args:
        processes: ``[{id, after?}]`` (mappings or objects with ``id`` / ``after``).

    Raises:
        TriccProcessError: ``E_SEGMENT_PROCESS``: an id that is a CPG process, ``main`` or declared twice,
            an ``after`` that is no CPG process, more than nine customs after one process (or before triage).
    """
    numbers: dict = {}
    counts: dict = {}
    for item in processes or ():
        pid = item.get("id") if isinstance(item, dict) else getattr(item, "id", None)
        after = item.get("after") if isinstance(item, dict) else getattr(item, "after", None)
        if not isinstance(pid, str) or not pid.strip():
            raise TriccProcessError("a custom process needs an id")
        pid = pid.strip()
        if pid in PROCESS_ORDER or pid == MAIN_PROCESS:
            raise TriccProcessError(
                f"{pid!r} is " + ("reserved (the root of the process chain)" if pid == MAIN_PROCESS
                                  else "a CPG process already") + "; give the custom process another id",
                where=f"tricc.yaml processes {pid!r}",
            )
        if pid in numbers:
            raise TriccProcessError(f"{pid!r} is declared twice", where=f"tricc.yaml processes {pid!r}")
        if after is not None and after not in PROCESS_ORDER:
            raise TriccProcessError(
                f"after {after!r} is not a CPG process ({', '.join(PROCESS_ORDER)})",
                where=f"tricc.yaml processes {pid!r}",
            )
        k = counts.get(after, 0) + (1 if after is not None else 0)
        if k > MAX_CUSTOM_PROCESSES:
            raise TriccProcessError(
                f"more than {MAX_CUSTOM_PROCESSES} custom processes "
                + (f"after {after!r}" if after else "without after"),
                where=f"tricc.yaml processes {pid!r}",
            )
        base = PROCESS_ORDER[after] if after is not None else 0
        numbers[pid] = base + CUSTOM_PROCESS_STEP * (k if after is not None else counts.get(None, 0))
        counts[after] = counts.get(after, 0) + 1
    return numbers


def all_process_numbers(custom: dict = None) -> dict:
    """The CPG processes and the custom ones (:func:`custom_process_numbers`), by number."""
    numbers = dict(PROCESS_ORDER)
    numbers.update(custom or {})
    return dict(sorted(numbers.items(), key=lambda item: item[1]))


def ordered_processes(custom: dict = None) -> list:
    """The process names in run order: the CPG processes and the custom ones, by number."""
    return list(all_process_numbers(custom))


def process_order(process, assigned: dict) -> int:
    """Canonical order of ``process`` (100, 200, 300… by ``PROCESSES`` rank).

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
