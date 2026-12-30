"""Linked department tasks: dependencies, hand-offs, loop escalation and closure gate."""
import os
import re
from datetime import date
from uuid import uuid4

from backend.core import input_guard
from backend.core.database import transaction
from backend.services import datasets
from backend.services.grievances import MissingTicket, InvalidTransition

OPEN_TICKET = ("Awaiting review", "Reopened")

def senior():
    return os.environ.get("JANSETU_SENIOR_OFFICER", "Senior Grievance Officer (demo)")

def _text(value, name, minimum=2):
    clean = input_guard.redact(value or "").strip()
    if len(clean) < minimum:
        raise InvalidTransition(f"{name} needs at least {minimum} characters.")
    return clean

def _department(db, name):
    """Only directory names are accepted, so a respelling cannot slip past loop detection."""
    wanted = str(name or "").strip().casefold()
    for row in datasets.load_datasets(db=db).departments.values():
        if row["department_name"].casefold() == wanted:
            return row["department_name"]
    raise InvalidTransition("Choose a department from the active directory.")

def _event(db, ticket, note):
    db.execute("INSERT INTO events(ticket,actor,note) VALUES (?,'Officer',?)", (ticket, note))

def history(db, ticket, events):
    """Rewrite stored task-ID notes into plain sentences. Stored events are not changed."""
    state = {}
    for t in db.execute("SELECT id,title,department FROM grievance_tasks WHERE ticket=?", (ticket,)).fetchall():
        moves = db.execute("SELECT from_dept,to_dept,outcome FROM task_transfers WHERE task=? ORDER BY seq",
                           (t["id"],)).fetchall()
        state[t["id"]] = [t["title"], moves[0]["from_dept"] if moves else t["department"], list(moves)]
    hidden = db.execute("SELECT 1 FROM policy_runs WHERE ticket=? AND restricted=1 LIMIT 1", (ticket,)).fetchone()
    result = []
    for event in events:
        kind, _, task_id = event["note"].rpartition(" — ")
        if task_id in state:
            title, dept, moves = state[task_id]
            outcome = {"Department task transferred": "moved",
                       "Hand-off loop stopped, escalated to senior officer": "blocked_loop",
                       "Senior officer assigned responsibility": "senior_assigned"}.get(kind)
            move = next((m for m in moves if m["outcome"] == outcome), None)
            if move:
                moves.remove(move)
            to = move["to_dept"] if move else dept
            note = {
                "Department task created": f"{dept} was assigned: {title}.",
                "Department task start": f"{dept} started work: {title}.",
                "Department task progress": f"{dept} reported progress: {title}.",
                "Department task complete": f"{dept} completed: {title}.",
                "Department task transferred": f"{dept} transferred “{title}” to {to}.",
                "Hand-off loop stopped, escalated to senior officer":
                    f"{dept} tried to return “{title}” to {to} without progress. "
                    "The transfer was stopped and a senior officer is now responsible.",
                "Senior officer assigned responsibility": f"Senior officer assigned “{title}” to {to}.",
            }.get(kind, event["note"])
            if outcome in ("moved", "senior_assigned"):
                state[task_id][1] = to
            event = {**event, "note": "Department task updated." if hidden else note}
        result.append(event)
    return result

def _ticket(db, ticket):
    row = db.execute("SELECT * FROM tickets WHERE id=?", (ticket,)).fetchone()
    if not row:
        raise MissingTicket("Tracking ID not found")
    return row

def _task(db, task_id):
    row = db.execute("SELECT * FROM grievance_tasks WHERE id=?", (task_id,)).fetchone()
    if not row:
        raise MissingTicket("Task not found")
    return row

def _waiting(db, task_id):
    return [r["title"] for r in db.execute(
        "SELECT t.title FROM task_dependencies d JOIN grievance_tasks t ON t.id=d.depends_on "
        "WHERE d.task=? AND t.status!='completed'", (task_id,))]

def _view(db, ticket):
    status = _ticket(db, ticket)["status"]
    tasks = []
    for row in db.execute("SELECT * FROM grievance_tasks WHERE ticket=? ORDER BY rowid", (ticket,)):
        t = dict(row)
        t["waiting_on"] = _waiting(db, t["id"])
        if t["status"] == "completed":
            t["state"] = "completed"
        elif t["escalated"]:
            t["state"] = "escalated"
        elif t["waiting_on"]:
            t["state"] = "waiting"
        else:
            t["state"] = "in_progress" if t["status"] == "in_progress" else "can_start"
        t["overdue"] = t["state"] != "completed" and t["deadline"] < date.today().isoformat()
        t["transfers"] = [dict(r) for r in db.execute(
            "SELECT from_dept,to_dept,from_owner,to_owner,reason,outcome,created "
            "FROM task_transfers WHERE task=? ORDER BY seq", (t["id"],))]
        tasks.append(t)
    return {"ticket": ticket, "ticket_status": status, "senior_officer": senior(), "tasks": tasks,
            "remaining": sum(t["required"] and t["state"] != "completed" for t in tasks)}

def view(path, ticket):
    with transaction(path) as db:
        return _view(db, ticket)

def alerts(path):
    with transaction(path) as db:
        return [dict(r) for r in db.execute(
            "SELECT id,ticket,title,department,owner FROM grievance_tasks "
            "WHERE escalated=1 AND status!='completed' ORDER BY rowid")]

def _add(db, ticket, title, department, owner, deadline, depends_on=(), required=True):
    if _ticket(db, ticket)["status"] not in OPEN_TICKET:
        raise InvalidTransition("Tasks can be added only while the grievance is awaiting review or reopened.")
    try:
        due = date.fromisoformat(deadline)
    except (TypeError, ValueError):
        raise InvalidTransition("Deadline must be a date (YYYY-MM-DD).") from None
    if due < date.today():
        raise InvalidTransition("Deadline cannot be in the past.")
    task_id = "TK-" + uuid4().hex
    # Dependencies can only point to tasks that already exist, so cycles are impossible.
    for dep in set(depends_on):
        if _task(db, dep)["ticket"] != ticket:
            raise InvalidTransition("A dependency must belong to the same grievance.")
    db.execute("INSERT INTO grievance_tasks(id,ticket,title,department,owner,deadline,required) VALUES (?,?,?,?,?,?,?)",
               (task_id, ticket, _text(title, "Title", 3), _department(db, department),
                _text(owner, "Owner"), due.isoformat(), int(required)))
    db.executemany("INSERT INTO task_dependencies(task,depends_on) VALUES (?,?)",
                   [(task_id, d) for d in set(depends_on)])
    _event(db, ticket, f"Department task created — {task_id}")
    return task_id

def add(path, ticket, **fields):
    with transaction(path, write=True) as db:
        _add(db, ticket, **fields)
        return _view(db, ticket)

def update(path, task_id, action, note):
    """action: start | progress | complete. Every action counts as real progress."""
    with transaction(path, write=True) as db:
        t = _task(db, task_id)
        if t["status"] == "completed":
            raise InvalidTransition("This task is already completed.")
        if t["escalated"]:
            raise InvalidTransition(f"Escalated: {senior()} must assign responsibility first.")
        waiting = _waiting(db, task_id)
        if waiting:
            raise InvalidTransition("Blocked until completed: " + ", ".join(waiting))
        if action == "start":
            if t["status"] != "open":
                raise InvalidTransition("This task has already started.")
            status, note = "in_progress", t["last_note"]
        else:
            note = _text(note, "Progress note", 10)
            if note.casefold() == t["last_note"].casefold():
                raise InvalidTransition("This note repeats the last one, so it is not new progress.")
            status = "completed" if action == "complete" else "in_progress"
        # Starting alone does not reset loop detection; only a new work note does.
        db.execute("UPDATE grievance_tasks SET status=?,last_note=?,progress=progress+? WHERE id=?",
                   (status, note, int(action != "start"), task_id))
        _event(db, t["ticket"], f"Department task {action} — {task_id}")
        return _view(db, t["ticket"])

def _record(db, t, to_dept, to_owner, reason, outcome):
    db.execute("INSERT INTO task_transfers(task,from_dept,to_dept,from_owner,to_owner,reason,progress_mark,outcome) "
               "VALUES (?,?,?,?,?,?,?,?)", (t["id"], t["department"], to_dept, t["owner"], to_owner,
                                            reason, t["progress"], outcome))

def transfer(path, task_id, department, owner, reason):
    with transaction(path, write=True) as db:
        t = _task(db, task_id)
        if t["status"] == "completed":
            raise InvalidTransition("A completed task cannot be transferred.")
        if t["escalated"]:
            raise InvalidTransition(f"Transfers are stopped. {senior()} is responsible.")
        department, owner = _department(db, department), _text(owner, "Owner")
        reason = _text(reason, "Reason", 5)
        if department.casefold() == t["department"].casefold():
            raise InvalidTransition("The task is already with this department.")
        # Loop: the target already held this task and no progress has been made since.
        held = db.execute("SELECT from_dept FROM task_transfers WHERE task=? AND progress_mark=? AND outcome='moved'",
                          (task_id, t["progress"])).fetchall()
        if any(r["from_dept"].casefold() == department.casefold() for r in held):
            _record(db, t, department, owner, reason, "blocked_loop")
            db.execute("UPDATE grievance_tasks SET escalated=1,owner=? WHERE id=?", (senior(), task_id))
            _event(db, t["ticket"], f"Hand-off loop stopped, escalated to senior officer — {task_id}")
        else:
            _record(db, t, department, owner, reason, "moved")
            db.execute("UPDATE grievance_tasks SET department=?,owner=?,status='open' WHERE id=?",
                       (department, owner, task_id))
            _event(db, t["ticket"], f"Department task transferred — {task_id}")
        return _view(db, t["ticket"])

def resolve_escalation(path, task_id, department, owner, deadline, decision):
    """Senior officer's binding assignment; keeps history and starts a fresh loop window."""
    with transaction(path, write=True) as db:
        t = _task(db, task_id)
        if not t["escalated"] or t["status"] == "completed":
            raise InvalidTransition("This task is not awaiting a senior decision.")
        department, owner = _department(db, department), _text(owner, "Owner")
        decision = _text(decision, "Decision", 10)
        try:
            due = date.fromisoformat(deadline)
        except (TypeError, ValueError):
            raise InvalidTransition("Deadline must be a date (YYYY-MM-DD).") from None
        if due < date.today():
            raise InvalidTransition("Deadline cannot be in the past.")
        _record(db, t, department, owner, decision, "senior_assigned")
        db.execute("UPDATE grievance_tasks SET department=?,owner=?,deadline=?,escalated=0,status='open',"
                   "progress=progress+1 WHERE id=?", (department, owner, due.isoformat(), task_id))
        _event(db, t["ticket"], f"Senior officer assigned responsibility — {task_id}")
        return _view(db, t["ticket"])

def departments(path):
    """Department names from whichever policy version is active."""
    with transaction(path) as db:
        rows = datasets.load_datasets(db=db).departments.values()
        return sorted({r["department_name"] for r in rows})

# key, pattern, category (first one the active policy has), title, waits for
RULES = (
    ("cable", r"(electric\w*|power) (pole|post)|विद्युत खांब|वीज खांब|बिजली का खंभा|\b(cables?|wires?)\b|(बिजली|विद्युत|वीज)[^।.]{0,12}तार", ("C010",), "Make the cable safe", ()),
    ("tree", r"\btree|झाड|पेड़", ("C034", "C016"), "Remove the fallen tree", ("cable",)),
    ("pipe", r"\bpipe|water (main|leak)|leaking water|water (supply )?line[^.]*(burst|leak|broke)|पाइप|पाईप|जलवाहिनी", ("C003",), "Repair burst pipe", ()),
    ("drain", r"\bdrain|sewage|sewer|water ?logg|गटार|नाली|सीवर", ("C008",), "Clear the drain", ()),
    ("waste", r"garbage|rubbish|\bwaste\b|litter|dump|कचरा", ("C006",), "Remove the waste", ()),
    ("light", r"street ?light(?! cable)|street lamp|light ?pole|lamp ?post|पथदिव|स्ट्रीट ?ला[इई]ट", ("C009",), "Inspect streetlight", ("cable",)),
    ("busstop", r"bus (stop|shelter)[^.]*(damag|broke|collaps)|(damag|broke|collaps)\w* (the |a )?bus (stop|shelter)", ("C021",), "Repair bus stop", ("cable", "tree")),
    ("school", r"school (building|wall|roof|compound)[^.]*(damag|broke|crack|collaps)", ("C020",), "Repair school structure", ("cable", "tree", "pipe")),
    ("health", r"mosquito|disease|health (risk|hazard)", ("C012",), "Inspect health risk", ()),
    ("road", r"pothole|(road|footpath|pavement)[^.]*(damag|break|broke|crack|cave)|(damag|broken|crack)[^.]*(road|footpath|pavement)|खड्ड|(रस्ता|रस्त्या|सड़क)[^।.]*(खराब|तुट|फुट|टूट|उखड)",
     ("C001",), "Repair road surface", ("cable", "tree", "pipe", "drain", "waste")),
)

def _auto(db, ticket):
    """Build linked tasks from the complaint text. Does nothing if tasks exist or nothing matches."""
    row = _ticket(db, ticket)
    if row["status"] not in OPEN_TICKET:
        return
    if db.execute("SELECT 1 FROM grievance_tasks WHERE ticket=? LIMIT 1", (ticket,)).fetchone():
        return
    if db.execute("SELECT 1 FROM policy_runs WHERE ticket=? AND restricted=1 LIMIT 1", (ticket,)).fetchone():
        return  # protected cases are planned by an officer
    # "No damage to the road" must not open a road task.
    text = re.sub(r"\bno damage\b[^.,;]*|\b(road|footpath|pavement) (is |was )?not (damaged|broken)", " ", row["complaint"].casefold())
    found = [r for r in RULES if re.search(r[1], text)]
    keys = {r[0] for r in found}
    if {"pipe", "drain"} <= keys and re.search(r"unclear|not clear|unsure|not sure|don.t know", text):
        found = [("source", "", ("C003",), "Find the water source", ())] + [r for r in found if r[0] not in ("pipe", "drain")]
    ds = datasets.load_datasets(db=db)
    saved = db.execute("SELECT taluka FROM ticket_policy_context WHERE ticket=?", (ticket,)).fetchone()
    taluka = (saved and saved["taluka"]) or ("Nanded" if "nanded" in row["locality"].casefold() else None)
    plan = []
    for key, _, categories, title, after in found:
        rule = next((r for r in (ds.effective(c, taluka)[0] for c in categories) if r), None)
        if rule is not None:
            plan.append((key, title, after, rule))
    if len({rule.responsible_department for *_, rule in plan}) < 2:
        return  # one department (or none) stays in the normal officer flow
    ids = {}
    for key, title, after, rule in plan:
        due = date.fromordinal(date.today().toordinal() + rule.sla_days).isoformat()
        ids[key] = _add(db, ticket, title, rule.responsible_department, rule.default_assignee, due,
                        [ids[a] for a in after if a in ids])

def auto_plan(path, ticket):
    with transaction(path, write=True) as db:
        _auto(db, ticket)
        return _view(db, ticket)

def board(path):
    """Plan any unplanned open grievance, then list only those shared between departments."""
    with transaction(path, write=True) as db:
        for row in db.execute("SELECT id FROM tickets WHERE status IN ('Awaiting review','Reopened')").fetchall():
            _auto(db, row["id"])
        items = []
        for row in db.execute("SELECT id,locality,complaint,status FROM tickets WHERE status!='Closed' ORDER BY rowid DESC").fetchall():
            data = _view(db, row["id"])
            found = data["tasks"]
            names = sorted({t["department"] for t in found})
            # A transfer can leave one department holding every task; keep that case visible.
            if len(found) < 2 or (len(names) < 2 and not any(t["transfers"] for t in found)):
                continue
            items.append({**dict(row), "departments": names, "remaining": data["remaining"],
                          "escalated": any(t["state"] == "escalated" for t in found)})
        return items

def seed_demo(path):
    """Burst pipe scenario. A new fictional grievance each time, so the demo can be repeated."""
    ticket = "JS-DEMO-PIPE-" + uuid4().hex[:8]
    with transaction(path, write=True) as db:
        db.execute("INSERT INTO tickets(id,locality,complaint,status) VALUES (?,'Demo Ward 04',"
                   "'Fictional burst pipe damaged the road and a streetlight.','Awaiting review')", (ticket,))
        db.execute("INSERT INTO events(ticket,actor,note) VALUES (?,'Citizen','Complaint submitted')", (ticket,))
        _auto(db, ticket)
        return _view(db, ticket)
