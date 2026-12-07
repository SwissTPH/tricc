"""Tests for the readable file names of FHIR package resources."""

from tricc_oo.converters.fhir.ids import readable_resource_filename

LONG = "imci_icrc_global_child_after_test_monitor_and_follow_up_of_patient"


def test_long_names_differing_after_the_cut_get_distinct_files():
    extract = {"resourceType": "StructureMap", "id": "d4dac286-69fc-5904-9856-c1c3add5b0d9", "name": f"{LONG}_extract"}
    task = {"resourceType": "StructureMap", "id": "e1638653-0051-5770-8589-5347cc0192ee", "name": f"{LONG}_task"}

    extract_file = readable_resource_filename(extract, prefix="StructureMap")
    task_file = readable_resource_filename(task, prefix="StructureMap")

    assert extract_file != task_file
    assert extract_file.endswith("-d4dac286.json")
    assert len(extract_file[len("StructureMap-"):-len(".json")]) <= 64


def test_names_already_cut_upstream_get_distinct_files():
    # structuremap.py / opensrp.py cut the StructureMap name to 64 characters before writing
    cut = "imci_icrc_global_child_after_test_monitor_and_follow_up_of_patie"
    extract = {"resourceType": "StructureMap", "id": "d4dac286-69fc-5904-9856-c1c3add5b0d9", "name": cut}
    task = {"resourceType": "StructureMap", "id": "e1638653-0051-5770-8589-5347cc0192ee", "name": cut}

    assert readable_resource_filename(extract, prefix="StructureMap") != readable_resource_filename(
        task, prefix="StructureMap"
    )


def test_short_name_is_unchanged():
    resource = {"resourceType": "Library", "id": "9a5c282c-f9d5-5b8e-aef0-a809ae5c48c1", "name": "demo_helper"}

    assert readable_resource_filename(resource, prefix="Library") == "Library-demo-helper.json"


def test_long_name_without_id_is_cut_as_before():
    resource = {"resourceType": "Library", "name": f"{LONG}_extract"}

    stem = readable_resource_filename(resource)[: -len(".json")]

    assert stem == "imci-icrc-global-child-after-test-monitor-and-follow-up-of-patie"
