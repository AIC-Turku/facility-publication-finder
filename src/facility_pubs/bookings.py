"""Private facility inputs: OpenIRIS booking export and staff list.

Both live in private/ (git-ignored). They never influence published outputs:
their score contributions go to git-ignored data/<year>/private/ files only.

private/bookings.csv  (one row per booking, or per group+instrument+year)
    group_leader   "Lastname, Firstname" (as in UTUPub author lists)
    instrument     instrument_id from AIC-Turku-database, or its name (optional)
    date           YYYY-MM-DD (or just YYYY)

private/staff.csv
    name           "Lastname, Firstname"
"""
import csv
import re
import unicodedata
from pathlib import Path

WINDOW_YEARS = 3  # a booking counts for papers published in the same or the next 3 years ...
GRACE_YEARS = 1   # ... and for papers published up to 1 year before it (user still active)


def name_key(name):
    """'Lastname, Firstname' / 'Firstname Lastname' -> ('lastname', 'f')."""
    n = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower().strip()
    if "," in n:
        last, _, first = n.partition(",")
    else:
        parts = n.split()
        last, first = (parts[-1], " ".join(parts[:-1])) if parts else ("", "")
    last = re.sub(r"[^a-z]", "", last)
    first = re.sub(r"[^a-z]", "", first)
    return last, first[:1]


def load_bookings(path=None):
    """{name_key: [(year, instrument), ...]} or {} when there is no export.

    group_leader may be any person linked to a booking (trainee or group head)."""
    from .config import private_root
    path = Path(path or private_root() / "bookings.csv")
    out = {}
    if not path.exists():
        return out
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            leader = (r.get("group_leader") or "").strip()
            year = re.match(r"\d{4}", (r.get("date") or "").strip())
            if leader and year:
                out.setdefault(name_key(leader), []).append(
                    (int(year.group(0)), (r.get("instrument") or "").strip().lower()))
    return out


def load_staff(path=None):
    """{name_key} of the staff list: one "Lastname, Firstname" per line (quoted or not), with or
    without a `name` header; in a table with more columns, its `name` column."""
    from .config import private_root
    path = Path(path or private_root() / "staff.csv")
    if not Path(path).exists():
        return set()
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [[c.strip() for c in r] for r in csv.reader(f) if any(c.strip() for c in r)]
    header = [c.lower() for c in rows[0]] if rows else []
    if "name" in header:
        rows = rows[1:]
        if len([c for c in header if c]) > 1:
            if any(len(r) != len(header) for r in rows):
                raise ValueError(f"{path}: a name with a comma needs quotes when there are more columns")
            rows = [[r[header.index("name")]] for r in rows]
    names = [", ".join(c for c in r if c) for r in rows]
    return {name_key(n) for n in names if n}


def booking_match(local_authors, paper_year, instruments_found, bookings):
    """(group_booked, booked_instrument_used) for one paper."""
    if not bookings or not paper_year:
        return False, False
    group, same_instrument = False, False
    found = {i.lower() for i in instruments_found}
    for a in local_authors or []:
        for year, inst in bookings.get(name_key(a), []):
            if -GRACE_YEARS <= int(paper_year) - year <= WINDOW_YEARS:
                group = True
                if inst and any(inst == f or inst in f or f in inst for f in found):
                    same_instrument = True
    return group, same_instrument


def _openiris_resources():
    """[(resource-name substring, instrument_id)] from facility.yaml `openiris_resources`."""
    from .config import load
    return [(str(k).lower(), v) for k, v in (load().raw.get("openiris_resources") or {}).items()]


def _openiris_resource_id(resource, mapping=None):
    r = (resource or "").strip().lower()
    mapping = _openiris_resources() if mapping is None else mapping
    return next((iid for key, iid in mapping if key in r), r)


def import_openiris(xlsx, out_dir=None):
    """Convert an OpenIRIS admin export (sheets 'Users', 'Training Requests') into
    private/bookings.csv and private/users.csv. Returns counts; prints no personal data.

    Each completed training gives a row for the trainee and for the head(s) of the
    trainee's group; each user's 'Latest use' gives a row without an instrument.
    """
    try:
        import openpyxl
    except ImportError:
        raise SystemExit('the OpenIRIS import needs openpyxl: pip install "facility-pubs[openiris]"') from None
    wb = openpyxl.load_workbook(xlsx, read_only=True)

    def sheet(name):
        rows = list(wb[name].iter_rows(values_only=True))
        return [dict(zip(rows[0], r)) for r in rows[1:]] if rows else []

    users, trainings = sheet("Users"), sheet("Training Requests")
    mapping = _openiris_resources()
    split = lambda s: [x.strip() for x in str(s or "").split(",") if x.strip()]
    heads_of_group = {}
    for u in users:
        if u.get("Group"):
            heads_of_group.setdefault(str(u["Group"]), set()).update(split(u.get("Group head(s) (name)")))

    def person(first, last):
        return f"{str(last).strip()}, {str(first).strip()}"

    rows, people = [], set()
    for t in trainings:
        if t.get("Training request status") != "Completed":
            continue
        date = str(t.get("Training request created") or "")[:10]
        inst = _openiris_resource_id(t.get("Resource"), mapping)
        who = person(t.get("First name"), t.get("Last name"))
        rows.append((who, inst, date))
        people.add(who)
        for head in heads_of_group.get(str(t.get("Training request group") or ""), ()):
            rows.append((head, inst, date))
            people.add(head)
    for u in users:
        date = str(u.get("Latest use") or "")[:10]
        who = person(u.get("First name"), u.get("Last name"))
        people.add(who)
        rows.append((who, "", date))
        for head in split(u.get("Group head(s) (name)")):
            rows.append((head, "", date))
            people.add(head)

    from .config import private_root
    out_dir = Path(out_dir or private_root())
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "bookings.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["group_leader", "instrument", "date"])
        w.writerows(sorted(set(rows)))
    with (out_dir / "users.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["name"])
        w.writerows([p] for p in sorted(people))
    return {"trainings": len(trainings), "users": len(users), "groups": len(heads_of_group),
            "booking_rows": len(set(rows)), "people": len(people)}
