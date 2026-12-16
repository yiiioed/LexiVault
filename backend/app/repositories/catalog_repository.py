"""SQLite operations for catalog. Callers supply the active connection."""


def update_metadata(db, fields, updated_at, document_id, expected_version):
    columns = {"title", "authors_json", "year", "abstract", "doi", "document_type", "reading_status"}
    if not fields or not fields.keys() <= columns:
        raise ValueError("Unsupported metadata column")
    assignments = ",".join(f"{key}=?" for key in fields)
    params = (*fields.values(), updated_at, document_id, expected_version)
    return db.execute(
        f"UPDATE documents SET {assignments},updated_at=?,metadata_version=metadata_version+1 WHERE id=? AND metadata_version=?",
        params,
    ).rowcount


def attachments(db, doc_id):
    return db.execute(
        """SELECT a.id,a.filename,a.mime,a.size_bytes,a.sha256,a.active_revision_id,
                r.page_count,r.parse_status FROM attachments a LEFT JOIN revisions r ON r.id=a.active_revision_id WHERE a.document_id=? ORDER BY a.created_at""",
        (doc_id,),
    )


def insert_source(db, params):
    return db.execute(
        "INSERT OR IGNORE INTO source_records(id,document_id,provider,external_id,url,license_hint,fetched_at) VALUES(?,?,?,?,?,?,?)",
        params,
    )


def source_versions(db, params):
    return db.execute(
        """SELECT external_id, document_id FROM source_records
                   WHERE provider=? AND (external_id=? OR substr(external_id,1,length(?) + 1)=? || 'v')
                   ORDER BY fetched_at DESC""",
        params,
    ).fetchall()


def document_by_hash(db, hash_value):
    return db.execute("SELECT document_id FROM attachments WHERE sha256=?", (hash_value,)).fetchone()


def document_by_doi(db, doi):
    return db.execute("SELECT id FROM documents WHERE doi=?", (doi,)).fetchone()


def sources(db, doc_id):
    return db.execute(
        "SELECT * FROM source_records WHERE document_id=? ORDER BY fetched_at DESC", (doc_id,)
    )


def clear_tags(db, doc_id):
    return db.execute("DELETE FROM document_tags WHERE document_id=?", (doc_id,))


def insert_tag(db, params):
    return db.execute("INSERT OR IGNORE INTO tags VALUES(?,?,?)", params)


def tag_id(db, value):
    return db.execute("SELECT id FROM tags WHERE name_key=?", (value,)).fetchone()


def attach_tag(db, params):
    return db.execute("INSERT OR IGNORE INTO document_tags VALUES(?,?)", params)


def document_tags(db, doc_id):
    return db.execute(
        "SELECT t.id,t.name FROM tags t JOIN document_tags d ON t.id=d.tag_id WHERE d.document_id=? ORDER BY t.name_key",
        (doc_id,),
    )


def tags(db):
    return db.execute("SELECT id,name FROM tags ORDER BY name_key")


def collection_by_id(db, collection_id):
    return db.execute("SELECT id FROM collections WHERE id=?", (collection_id,)).fetchone()


def create_collection(db, params):
    return db.execute("INSERT INTO collections VALUES(?,?,?,?,?)", params)


def collections(db):
    return db.execute("SELECT * FROM collections ORDER BY created_at")


def collect(db, params):
    return db.execute("INSERT OR IGNORE INTO collection_items VALUES(?,?)", params)


def annotations(db, doc_id):
    return db.execute("SELECT * FROM annotations WHERE document_id=? ORDER BY created_at", (doc_id,))


def find_revision(db, params):
    return db.execute(
        "SELECT r.id,r.page_count FROM revisions r JOIN attachments a ON r.attachment_id=a.id WHERE a.document_id=? AND (r.id=? OR r.source_hash=?)",
        params,
    ).fetchone()


def insert_annotation(db, params):
    return db.execute(
        "INSERT INTO annotations(id,document_id,revision_id,note_id,page,quote,comment,bbox_json,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
        params,
    )


def citations(db, value):
    return db.execute("SELECT * FROM note_citations WHERE note_id=?", (value,))
