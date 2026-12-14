import hashlib
import hmac

from django.contrib.auth.hashers import BasePasswordHasher


class AncienPBKDF2(BasePasswordHasher):
    """Vérifie les mots de passe de l'ancien serveur ; Django les ré-encode au format courant à la connexion."""
    algorithm = "atelier_pbkdf2"

    def encode(self, password, salt):
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 600000)
        return f"{self.algorithm}${salt}${digest.hex()}"

    def decode(self, encoded):
        algorithm, salt, digest = encoded.split("$", 2)
        return {"algorithm": algorithm, "salt": salt, "hash": digest}

    def verify(self, password, encoded):
        return hmac.compare_digest(self.encode(password, self.decode(encoded)["salt"]), encoded)

    def safe_summary(self, encoded):
        return {"algorithm": self.algorithm}

    def must_update(self, encoded):
        return True
