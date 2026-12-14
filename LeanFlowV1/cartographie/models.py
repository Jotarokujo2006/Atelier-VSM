import uuid
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models


class Utilisateur(AbstractUser):
    class Role(models.TextChoices):
        ADMIN = "admin", "Administrateur"
        ANALYSTE = "analyste", "Analyste"
        LECTEUR = "lecteur", "Lecteur"

    role = models.CharField("rôle", max_length=10, choices=Role.choices, default=Role.LECTEUR)

    class Meta:
        verbose_name = "utilisateur"

    def save(self, *args, **kwargs):
        # Un superutilisateur créé par « createsuperuser » administre aussi l'atelier.
        if self.is_superuser:
            self.role = self.Role.ADMIN
        self.is_staff = self.role == self.Role.ADMIN
        super().save(*args, **kwargs)

    @property
    def est_admin(self):
        return self.role == self.Role.ADMIN

    @property
    def peut_transcrire(self):
        return self.role in (self.Role.ADMIN, self.Role.ANALYSTE)


class CartographieQuerySet(models.QuerySet):
    def visibles_par(self, utilisateur):
        if utilisateur.est_admin:
            return self
        if utilisateur.role == Utilisateur.Role.ANALYSTE:
            return self.filter(models.Q(proprietaire=utilisateur) | models.Q(etat=Cartographie.Etat.VALIDE))
        return self.filter(etat=Cartographie.Etat.VALIDE)


def chemin_audio(instance, nom):
    return f"{instance.pk.hex}/source{Path(nom).suffix.lower()}"


class Cartographie(models.Model):
    class Etat(models.TextChoices):
        ATTENTE = "attente", "En attente"
        TRANSCRIPTION = "transcription", "Transcription en cours"
        BROUILLON = "brouillon", "À vérifier"
        VALIDE = "valide", "Validée"
        ERREUR = "erreur", "Échec du traitement"

    class Qualite(models.TextChoices):
        RAPIDE = "rapide", "Rapide"
        EQUILIBREE = "equilibree", "Équilibrée"
        PRECISION = "precision", "Haute précision"

    EN_COURS = (Etat.ATTENTE, Etat.TRANSCRIPTION)

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    proprietaire = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                     related_name="cartographies", verbose_name="propriétaire")
    nom = models.CharField("enregistrement", max_length=240)
    qualite = models.CharField("qualité", max_length=12, choices=Qualite.choices, default=Qualite.EQUILIBREE)
    etat = models.CharField("état", max_length=14, choices=Etat.choices, default=Etat.ATTENTE, db_index=True)
    audio = models.FileField(upload_to=chemin_audio, blank=True)
    cree = models.DateTimeField("créée le", auto_now_add=True)
    modifie = models.DateTimeField("modifiée le", auto_now=True)
    revision = models.PositiveIntegerField(default=0)
    projet = models.JSONField(null=True, blank=True)
    transcription = models.TextField(blank=True)
    notes = models.JSONField(default=list, blank=True)
    erreur = models.TextField(blank=True)

    objects = CartographieQuerySet.as_manager()

    class Meta:
        ordering = ["-cree"]
        verbose_name = "cartographie"

    def __str__(self):
        return self.titre

    @property
    def titre(self):
        return (self.projet or {}).get("nom") or Path(self.nom).stem

    @property
    def en_cours(self):
        return self.etat in self.EN_COURS

    @property
    def nb_etapes(self):
        return len((self.projet or {}).get("etapes") or [])

    def modifiable_par(self, utilisateur):
        return utilisateur.est_admin or (utilisateur.role == Utilisateur.Role.ANALYSTE and self.proprietaire_id == utilisateur.pk)

    def supprimer_audio(self):
        if self.audio:
            dossier = Path(self.audio.path).parent
            self.audio.delete(save=False)
            if dossier.exists() and not any(dossier.iterdir()):
                dossier.rmdir()
