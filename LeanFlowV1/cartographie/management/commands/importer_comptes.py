"""Reprend les comptes de l'ancienne base instance/atelier.sqlite3 (mots de passe inchangés). Les cartes ne sont pas reprises."""
import sqlite3
from contextlib import closing

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from cartographie.models import Utilisateur


class Command(BaseCommand):
    help = "Importe les comptes de l'ancien serveur."

    def handle(self, *args, **options):
        ancienne = settings.DATA / "atelier.sqlite3"
        if not ancienne.exists():
            raise CommandError(f"Ancienne base introuvable : {ancienne}")
        with closing(sqlite3.connect(ancienne)) as db:
            comptes = db.execute("SELECT login, role, salt, digest FROM users").fetchall()
        for login, role, salt, digest in comptes:
            if Utilisateur.objects.filter(username=login).exists():
                self.stdout.write(f"{login} existe déjà, ignoré.")
                continue
            Utilisateur.objects.create(username=login, role=role, is_superuser=role == "admin",
                                       password=f"atelier_pbkdf2${salt.hex()}${digest.hex()}")
            self.stdout.write(f"{login} importé ({role}).")
