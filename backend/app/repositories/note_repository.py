"""SQLite operations for note. Callers supply the active connection."""


def note_state(db, note_id):
    return db.execute("SELECT content_hash,missing FROM notes WHERE id=?", (note_id,)).fetchone()


def sync_note(db, params):
    return db.execute(
        "UPDATE notes SET content_hash=?,missing=?,revision_no=revision_no+1,updated_at=? WHERE id=?",
        params,
    )


def clear_citations(db, note_id):
    return db.execute("DELETE FROM note_citations WHERE note_id=?", (note_id,))


def find_revision(db, params):
    return db.execute(
        "SELECT r.id,r.page_count FROM revisions r JOIN attachments a ON a.id=r.attachment_id WHERE a.document_id=? AND (r.id=? OR r.source_hash=?)",
        params,
    ).fetchone()


def insert_citation(db, params):
    return db.execute("INSERT OR IGNORE INTO note_citations VALUES(?,?,?,?,?,?,?)", params)


def insert_note(db, params):
    return db.execute(
        "INSERT INTO notes(id,document_id,rel_path,content_hash,created_at,updated_at) VALUES(?,?,?,?,?,?)",
        params,
    )


def plan_by_path(db, value):
    return db.execute("SELECT id FROM plans WHERE rel_path=?", (value,)).fetchone()


def document_by_path(db, path):
    return db.execute("SELECT document_id FROM notes WHERE rel_path=?", (path,)).fetchone()


def detach_note(db, doc_id):
    return db.execute("DELETE FROM notes WHERE document_id=?", (doc_id,))
