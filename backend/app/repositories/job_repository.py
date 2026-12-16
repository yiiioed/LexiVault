"""SQLite operations for job. Callers supply the active connection."""


def insert_job(db, params):
    return db.execute(
        "INSERT INTO jobs(id,kind,document_id,created_at,updated_at) VALUES(?,?,?,?,?)", params
    )


def by_id(db, job_id):
    return db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()


def transition(db, params):
    return db.execute(
        "UPDATE jobs SET status=?,stage=?,error_code=?,error_message=?,retry_count=retry_count+?,heartbeat=?,updated_at=? WHERE id=?",
        params,
    )


def list_jobs(db):
    return db.execute("SELECT * FROM jobs ORDER BY created_at DESC LIMIT 200")
