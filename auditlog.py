"""Append-only decision record, shared by both apps.

Rules (from the design note, now enforced in the database itself):
  * no updates, no deletes: SQLite triggers refuse them
  * an override is its own row: it keeps the recommendation it rejected
    (proposed_action) next to the reason, and is never an edit of anything
  * every row stores a copy of the inputs it was decided on, and a short
    fingerprint of them, so a decision can be re-run months later with the
    numbers that were current at the time

Where the file lives: next to the code, or wherever TWIN_DB points. On
Streamlit Community Cloud the disk is wiped when the app sleeps or redeploys,
so download the log (button in the app) after a session; point TWIN_DB at a
persistent disk, or swap this module for PostgreSQL, for anything beyond the
prototype. Nothing else in the code changes if you do.
"""
import os, json, sqlite3, hashlib, datetime
from contextlib import contextmanager
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.environ.get('TWIN_DB', os.path.join(HERE, 'decisions.db'))

COLS = ['id', 'rec_id', 'timestamp', 'app', 'scenario', 'proposed_action', 'cost',
        'binding_constraint', 'status', 'approver', 'override_reason',
        'assumptions_fingerprint', 'inputs_json']

_SCHEMA = """
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rec_id TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    app TEXT NOT NULL,
    scenario TEXT,
    proposed_action TEXT,
    cost REAL,
    binding_constraint TEXT,
    status TEXT NOT NULL CHECK (status IN ('APPROVED', 'OVERRIDDEN')),
    approver TEXT NOT NULL,
    override_reason TEXT,
    assumptions_fingerprint TEXT NOT NULL,
    inputs_json TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS no_update BEFORE UPDATE ON decisions
BEGIN SELECT RAISE(ABORT, 'decision record is append-only'); END;
CREATE TRIGGER IF NOT EXISTS no_delete BEFORE DELETE ON decisions
BEGIN SELECT RAISE(ABORT, 'decision record is append-only'); END;
"""


@contextmanager
def _connect(db=None):
    """Open, commit on success, and always close (Windows locks open files)."""
    con = sqlite3.connect(db or DB)
    try:
        con.executescript(_SCHEMA)
        yield con
        con.commit()
    finally:
        con.close()


def _jsonable(x):
    if isinstance(x, dict):
        return {str(k): _jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, set)):
        return [_jsonable(v) for v in x]
    if isinstance(x, float) and x == float('inf'):
        return 'inf'
    return x


def fingerprint(inputs):
    """Short, stable id for a set of inputs: same numbers, same fingerprint."""
    blob = json.dumps(_jsonable(inputs), sort_keys=True, default=str)
    return hashlib.sha256(blob.encode('utf-8')).hexdigest()[:12], blob


def append(app, scenario, proposed_action, cost, binding_constraint, status,
           approver, inputs, override_reason='', db=None):
    """Write one decision. Returns its rec_id."""
    fp, blob = fingerprint(inputs)
    with _connect(db) as con:
        n = con.execute('SELECT COUNT(*) FROM decisions WHERE app = ?', (app,)).fetchone()[0]
        prefix = 'REC' if app == 'abc' else 'NET'
        rec_id = f'{prefix}-{n + 1:03d}'
        con.execute(
            'INSERT INTO decisions (rec_id, timestamp, app, scenario, proposed_action, cost, '
            'binding_constraint, status, approver, override_reason, '
            'assumptions_fingerprint, inputs_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
            (rec_id, datetime.datetime.now().isoformat(timespec='seconds'), app, scenario,
             proposed_action, round(float(cost), 2), binding_constraint, status, approver,
             override_reason, fp, blob))
    return rec_id


def read(app=None, db=None, with_inputs=False):
    with _connect(db) as con:
        q = 'SELECT * FROM decisions' + (' WHERE app = ?' if app else '') + ' ORDER BY id'
        df = pd.read_sql_query(q, con, params=(app,) if app else ())
    if not with_inputs and 'inputs_json' in df:
        df = df.drop(columns=['inputs_json'])
    return df


def csv_bytes(app=None, db=None):
    return read(app, db, with_inputs=True).to_csv(index=False).encode('utf-8')
