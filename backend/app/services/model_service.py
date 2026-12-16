from uuid import uuid4

from ..core.exceptions import StoreError
from ..db.database import begin_write, connect
from ..repositories import model_repository as repo
from .credential_service import CredentialVault


class ModelService:
    def __init__(self, path):
        self.path = path
        self.vault = CredentialVault(path)

    def catalog(self, owner):
        with connect(self.path) as db:
            db.execute("BEGIN")
            return repo.catalog(db, owner)

    def _key(self, owner, row):
        return self.vault.model_key(owner, row["id"], row["base_url"], row["ciphertext"])

    def credentials(self, owner, body):
        if body.api_key:
            return body.api_key.get_secret_value()
        if not body.provider_id:
            raise StoreError("请填写 API Key。", 422)
        with connect(self.path) as db:
            row = repo.provider(db, owner, body.provider_id)
        if row["base_url"] != body.base_url:
            raise StoreError("更改 API 地址后，请重新填写密钥。", 422)
        return self._key(owner, row)

    def save(self, owner, body):
        provider_id = body.provider_id or uuid4().hex
        key = self.credentials(owner, body)
        ciphertext = self.vault.encrypt_model_key(owner, provider_id, body.base_url, key)
        with connect(self.path) as db:
            begin_write(db)
            repo.save(db, owner, provider_id, body, ciphertext)
            return repo.catalog(db, owner)

    def delete(self, owner, provider_id, version):
        with connect(self.path) as db:
            begin_write(db)
            repo.delete(db, owner, provider_id, version)
            return repo.catalog(db, owner)

    def select(self, owner, model_id):
        with connect(self.path) as db:
            begin_write(db)
            repo.select(db, owner, model_id)
            return repo.catalog(db, owner)

    def chat_target(self, owner, model_id):
        with connect(self.path) as db:
            row = repo.available_model(db, owner, model_id)
        return row["base_url"], row["model_id"], self._key(owner, row)
