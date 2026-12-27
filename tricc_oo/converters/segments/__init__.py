"""Intervention segments and dispatch entries (feature/20261224-dmn-dispatch.md §2.1, §2.2).

An intervention with ``segments:`` lists which activity runs in which process, in order. For each
output being built, before the input strategies read the files:

1. the activity files of the project are scanned (ids, root, labels, the pages they call);
2. every entry gets its process (its own, else its activity's process: the ``process`` of a page rooted
   by ``start``, else its one process label) and its number (:data:`~tricc_oo.visitors.utils.PROCESS_ORDER`
   in hundreds, or the number of a custom process of tricc.yaml ``processes:``; + 1 for each earlier
   entry of the same process);
3. a dispatch entry is resolved (:func:`resolve_entry`, the reference algorithm, tested by
   ``tests/data/dispatch_vectors.json``): its inputs are bound by name and folded for the output, the
   table's rows evaluated, and the entry gives
   - ``static``: one target (or nothing) known at export;
   - ``onoff``: one target, or nothing, chosen by patient data: every output writes the target's row
     condition as the relevance of the segment page (its call and its end);
   - ``switch``: two targets or more chosen by patient data, for an output with the feature
     ``runtime_segment_dispatch``: one segment page per target, each started by its row condition;
   - ``inline``: the same, for any other output (ODK, CHT, …): one segment page per target too, each
     started by its row condition made exclusive by the hit policy, so the form holds every target;
4. one segment page per target is written (YAML, read by ``YamlStrategy``): a main start with the
   entry's process, a Go to the activity with the entry's ``args``, an activity end. Its id is
   ``<intervention>__<number>_<process>``, the same in every build;
5. the files to read are computed: the segments' activities, the activities they reach, and the
   intervention's ``activity:`` list (activities reached otherwise).
"""

from tricc_oo.converters.segments.dispatch import (
    DispatchResolution,
    DispatchRow,
    DispatchTarget,
    INLINE,
    ONOFF,
    PER_TARGET,
    STATIC,
    SWITCH,
    bind_dispatch_inputs,
    exclusive_conditions,
    resolve_dispatch,
    resolve_entry,
)
from tricc_oo.converters.segments.errors import (
    TriccSegmentError,
    render,
)
from tricc_oo.converters.segments.numbering import (
    MAX_ENTRIES_PER_PROCESS,
    NumberedEntry,
    activity_process,
    entry_process,
    number_entries,
    segment_page_id,
)
from tricc_oo.converters.segments.pages import (
    SEGMENT_MARK,
    SegmentPage,
    segment_pages_yaml,
)
from tricc_oo.converters.segments.plan import (
    RUNTIME_SEGMENT_DISPATCH,
    SegmentPlan,
    check_mixed,
    check_targets,
    plan_segments,
)
from tricc_oo.converters.segments.scan import (
    ActivityFile,
    DuplicateActivity,
    activity_labels,
    is_process_label,
    merge_activities,
    process_labels,
    scan_activity_files,
)

__all__ = [
    "ActivityFile",
    "DispatchResolution",
    "DispatchRow",
    "DispatchTarget",
    "DuplicateActivity",
    "INLINE",
    "MAX_ENTRIES_PER_PROCESS",
    "NumberedEntry",
    "ONOFF",
    "PER_TARGET",
    "RUNTIME_SEGMENT_DISPATCH",
    "SEGMENT_MARK",
    "STATIC",
    "SWITCH",
    "SegmentPage",
    "SegmentPlan",
    "TriccSegmentError",
    "activity_labels",
    "activity_process",
    "bind_dispatch_inputs",
    "check_mixed",
    "check_targets",
    "entry_process",
    "exclusive_conditions",
    "is_process_label",
    "merge_activities",
    "number_entries",
    "plan_segments",
    "process_labels",
    "render",
    "resolve_dispatch",
    "resolve_entry",
    "scan_activity_files",
    "segment_page_id",
    "segment_pages_yaml",
]
