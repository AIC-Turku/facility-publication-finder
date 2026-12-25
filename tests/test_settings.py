"""Every setting in facility.yaml is read by the code; a misspelt one is refused."""
import copy

import pytest
import yaml

from facility_pubs import bookings
from facility_pubs.config import FACILITIES, load

TEMPLATE = yaml.safe_load((FACILITIES / "template" / "facility.yaml").read_text(encoding="utf-8"))


def places(node, path=()):
    """Every named setting in the file. Ids of instruments and techniques are free names, not settings."""
    if isinstance(node, dict):
        for key, value in node.items():
            if path not in {("instruments",), ("techniques",)}:
                yield (*path, key)
            yield from places(value, (*path, key))
    elif isinstance(node, list):
        for i, value in enumerate(node):
            yield from places(value, (*path, i))


def misspelt(path):
    """The template with one setting renamed."""
    raw = copy.deepcopy(TEMPLATE)
    parent = raw
    for step in path[:-1]:
        parent = parent[step]
    parent[f"{path[-1]}x"] = parent.pop(path[-1])
    return raw


@pytest.mark.parametrize("path", list(places(TEMPLATE)), ids=lambda path: ".".join(map(str, path)))
def test_a_misspelt_setting_is_refused(path, tmp_path):
    file = tmp_path / "facility.yaml"
    file.write_text(yaml.safe_dump(misspelt(path)), encoding="utf-8")
    with pytest.raises(ValueError, match=str(file)):
        load(file)


def test_the_message_names_the_closest_setting(tmp_path):
    file = tmp_path / "facility.yaml"
    file.write_text(yaml.safe_dump(misspelt(("europepmc_grant_numbers",))), encoding="utf-8")
    with pytest.raises(ValueError, match=r"europepmc_grant_numbersx \(did you mean europepmc_grant_numbers\?\)"):
        load(file)


@pytest.mark.parametrize("facility", sorted(p.parent.name for p in FACILITIES.glob("*/facility.yaml")))
def test_the_facilities_in_the_repository_load(facility):
    assert load(FACILITIES / facility / "facility.yaml").score


def test_the_booking_names_of_the_facility_are_used(monkeypatch):
    monkeypatch.setenv("PUBS_FACILITY", "aic-turku")
    assert bookings._openiris_resource_id("Zeiss LSM880 room 3") == "scope-zeiss-lsm-880-with-airyscan"
