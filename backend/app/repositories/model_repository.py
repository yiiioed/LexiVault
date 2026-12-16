from uuid import uuid4

from ..core.exceptions import StoreError


def provider(db, owner, provider_id):
    row = db.execute("SELECT * FROM model_providers WHERE user_id=? AND id=?", (owner, provider_id)).fetchone()
    if not row:
        raise StoreError("模型提供商不存在，请刷新设置。", 404)
    return row


def available_model(db, owner, model_id):
    row = db.execute(
        """SELECT p.*, m.model_id FROM model_providers p JOIN provider_models m ON p.id=m.provider_id
           WHERE p.user_id=? AND m.id=? AND p.enabled=1 AND m.enabled=1""",
        (owner, model_id),
    ).fetchone()
    if not row:
        raise StoreError("模型已停用或不可用，请重新选择。", 409)
    return row


def catalog(db, owner):
    rows = db.execute(
        "SELECT id,name,base_url,enabled,version FROM model_providers WHERE user_id=? ORDER BY rowid", (owner,)
    )
    providers = {row["id"]: dict(row, enabled=bool(row["enabled"]), models=[]) for row in rows}
    selected = None
    for row in db.execute(
        """SELECT m.* FROM provider_models m JOIN model_providers p ON p.id=m.provider_id
           WHERE p.user_id=? ORDER BY m.rowid""", (owner,)
    ):
        item = providers[row["provider_id"]]
        item["models"].append(dict(id=row["id"], model_id=row["model_id"], enabled=bool(row["enabled"])))
        if row["selected"] and item["enabled"] and row["enabled"]:
            selected = row["id"]
    return {"providers": list(providers.values()), "selected": selected}


def select(db, owner, model_id):
    available_model(db, owner, model_id)
    db.execute(
        """UPDATE provider_models SET selected=(id=?) WHERE provider_id IN
           (SELECT id FROM model_providers WHERE user_id=?)""", (model_id, owner)
    )


def delete(db, owner, provider_id, version):
    result = db.execute("DELETE FROM model_providers WHERE id=? AND user_id=? AND version=?",
                        (provider_id, owner, version))
    if not result.rowcount:
        raise StoreError("提供商已变更，请重新打开设置。", 409)


def save(db, owner, provider_id, body, ciphertext):
    name = body.name.strip()
    if not name or len({m.model_id for m in body.models}) != len(body.models):
        raise StoreError("请填写厂商名称并检查重复的模型 ID。", 422)
    if db.execute("SELECT 1 FROM model_providers WHERE user_id=? AND name=? COLLATE NOCASE AND id<>?",
                  (owner, name, provider_id)).fetchone():
        raise StoreError("该厂商名称已存在，请换一个名称。", 409)
    if body.provider_id:
        old = provider(db, owner, provider_id)
        if old["version"] != body.version:
            raise StoreError("配置已在其他页面修改，请重新打开设置。", 409)
        db.execute("""UPDATE model_providers SET name=?, base_url=?, ciphertext=?, enabled=?,
                      version=version+1 WHERE id=? AND user_id=?""",
                   (name, body.base_url, ciphertext, body.enabled, provider_id, owner))
        if old["base_url"] != body.base_url:
            db.execute("DELETE FROM provider_models WHERE provider_id=?", (provider_id,))
    else:
        db.execute("INSERT INTO model_providers(id,user_id,name,base_url,ciphertext,enabled) VALUES(?,?,?,?,?,?)",
                   (provider_id, owner, name, body.base_url, ciphertext, body.enabled))
    existing = {r[0] for r in db.execute("SELECT model_id FROM provider_models WHERE provider_id=?", (provider_id,))}
    for model in body.models:
        existing.discard(model.model_id)
        db.execute("""INSERT INTO provider_models(id,provider_id,model_id,enabled) VALUES(?,?,?,?)
                      ON CONFLICT(provider_id,model_id) DO UPDATE SET enabled=excluded.enabled,
                      selected=CASE WHEN excluded.enabled AND ? THEN selected ELSE 0 END""",
                   (uuid4().hex, provider_id, model.model_id, model.enabled, body.enabled))
    db.executemany("DELETE FROM provider_models WHERE provider_id=? AND model_id=?",
                   [(provider_id, key) for key in existing])
