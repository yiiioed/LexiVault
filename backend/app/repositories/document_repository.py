"""SQLite operations for document. Callers supply the active connection."""


def document_query():
    return """SELECT d.*,a.id AS attachment_id,a.filename,a.rel_path,a.sha256,a.size_bytes,
        r.id AS revision_id,COALESCE(r.page_count,0) AS page_count,COALESCE(r.parse_status,'not_started') AS parse_status,
        COALESCE(p.last_page,1) AS last_page,n.id AS note_id,n.rel_path AS note_path,
        COALESCE((SELECT provider FROM source_records s WHERE s.document_id=d.id ORDER BY fetched_at DESC LIMIT 1),'local') AS source,
        COALESCE((SELECT url FROM source_records s WHERE s.document_id=d.id ORDER BY fetched_at DESC LIMIT 1),'') AS source_url
        FROM documents d LEFT JOIN attachments a ON a.id=d.primary_attachment_id
        LEFT JOIN revisions r ON r.id=a.active_revision_id
        LEFT JOIN reading_progress p ON p.document_id=d.id
        LEFT JOIN notes n ON n.document_id=d.id AND n.kind='reading'"""


def attachments(db):
    return db.execute("SELECT * FROM attachments")


def move_attachment(db, params):
    return db.execute("UPDATE attachments SET rel_path=?,filename=? WHERE id=?", params)


def attachment_by_hash(db, sha):
    return db.execute("SELECT * FROM attachments WHERE sha256=?", (sha,)).fetchone()


def list_documents(db):
    return db.execute(document_query() + " ORDER BY d.created_at DESC")


def document_by_id(db, doc_id):
    return db.execute(document_query() + " WHERE d.id=?", (doc_id,)).fetchone()


def insert_document(db, params):
    return db.execute(
        "INSERT INTO documents(id,title,authors_json,year,abstract,doi,document_type,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
        params,
    )


def insert_attachment(db, params):
    return db.execute(
        "INSERT INTO attachments(id,document_id,filename,rel_path,mime,size_bytes,sha256,created_at) VALUES(?,?,?,?,?,?,?,?)",
        params,
    )


def insert_revision(db, params):
    return db.execute(
        "INSERT INTO revisions(id,attachment_id,source_hash,page_count,created_at) VALUES(?,?,?,?,?)",
        params,
    )


def activate_revision(db, params):
    return db.execute("UPDATE attachments SET active_revision_id=? WHERE id=?", params)


def set_primary(db, params):
    return db.execute(
        "UPDATE documents SET primary_attachment_id=?,updated_at=? WHERE id=? AND primary_attachment_id IS NULL",
        params,
    )


def initialize_progress(db, params):
    return db.execute("INSERT OR IGNORE INTO reading_progress VALUES(?,?,1,?)", params)


def set_position(db, params):
    return db.execute(
        "INSERT INTO reading_progress VALUES(?,?,?,?) ON CONFLICT(document_id) DO UPDATE SET revision_id=excluded.revision_id,last_page=excluded.last_page,updated_at=excluded.updated_at",
        params,
    )


def mark_reading(db, doc_id):
    return db.execute(
        "UPDATE documents SET reading_status=CASE WHEN reading_status='unread' THEN 'reading' ELSE reading_status END WHERE id=?",
        (doc_id,),
    )
