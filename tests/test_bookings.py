"""An OpenIRIS export becomes the private booking list, with the instrument ids of the facility."""
import csv

import pytest

from facility_pubs.bookings import booking_match, import_openiris, load_bookings, load_staff

openpyxl = pytest.importorskip("openpyxl")

LSM880 = "scope-zeiss-lsm-880-with-airyscan"
USERS = [
    ("First name", "Last name", "Group", "Group head(s) (name)", "Latest use"),
    ("Tiina", "Trainee", "Invented lab", "Hanna Head, Harri Boss", "2024-05-01"),
    ("Olli", "Other", None, None, None),
]
TRAININGS = [
    ("First name", "Last name", "Training request group", "Training request status",
     "Training request created", "Resource"),
    ("Tiina", "Trainee", "Invented lab", "Completed", "2023-03-02 10:00", "Zeiss LSM880 room 3"),
    ("Tiina", "Trainee", "Invented lab", "Cancelled", "2021-01-01 10:00", "Zeiss LSM880 room 3"),
    ("Olli", "Other", None, "Completed", "2022-02-02 09:00", "Unlisted device"),
]


@pytest.fixture
def imported(tmp_path, monkeypatch):
    """The folder and the counts after importing an invented export."""
    monkeypatch.setenv("PUBS_FACILITY", "aic-turku")
    book = openpyxl.Workbook()
    for title, rows in (("Users", USERS), ("Training Requests", TRAININGS)):
        sheet = book.create_sheet(title)
        for row in rows:
            sheet.append(row)
    book.save(tmp_path / "export.xlsx")
    return tmp_path, import_openiris(tmp_path / "export.xlsx", tmp_path / "private")


def test_only_completed_trainings_count_for_the_trainee_and_the_group_heads(imported):
    folder, counts = imported
    with (folder / "private" / "bookings.csv").open(encoding="utf-8", newline="") as file:
        rows = {tuple(row.values()) for row in csv.DictReader(file)}
    assert rows == {
        ("Trainee, Tiina", LSM880, "2023-03-02"),
        ("Hanna Head", LSM880, "2023-03-02"),
        ("Harri Boss", LSM880, "2023-03-02"),
        ("Other, Olli", "unlisted device", "2022-02-02"),
        ("Trainee, Tiina", "", "2024-05-01"),
        ("Hanna Head", "", "2024-05-01"),
        ("Harri Boss", "", "2024-05-01"),
        ("Other, Olli", "", ""),
    }
    assert counts == {"trainings": 3, "users": 2, "groups": 1, "booking_rows": 8, "people": 4}


def test_an_imported_booking_is_matched_to_a_paper_that_used_the_instrument(imported):
    # The export writes "Hanna Head", and the author list of a paper "Head, Hanna".
    bookings = load_bookings(imported[0] / "private" / "bookings.csv")
    assert booking_match(["Head, Hanna"], 2024, [LSM880], bookings) == (True, True)
    assert booking_match(["Head, Hanna"], 2024, ["another-instrument"], bookings) == (True, False)
    assert booking_match(["Head, Hanna"], 2015, [LSM880], bookings) == (False, False)
    assert booking_match(["Stranger, Sam"], 2024, [LSM880], bookings) == (False, False)


@pytest.mark.parametrize("text", [
    "Example, Ada\nSample, Bo\n", '"Example, Ada"\n"Sample, Bo"\n', "name\nExample, Ada\nSample, Bo\n",
    'name\n"Example, Ada"\n"Sample, Bo"\n', 'name,role\n"Example, Ada",x\n"Sample, Bo",y\n'])
def test_the_staff_list_is_read_as_the_notebook_describes_it(tmp_path, text):
    (tmp_path / "staff.csv").write_text(text)
    assert load_staff(tmp_path / "staff.csv") == {("example", "a"), ("sample", "b")}


def test_a_staff_table_with_broken_names_is_refused(tmp_path):
    (tmp_path / "staff.csv").write_text("name,role\nExample, Ada,x\n")
    with pytest.raises(ValueError, match="needs quotes"):
        load_staff(tmp_path / "staff.csv")
