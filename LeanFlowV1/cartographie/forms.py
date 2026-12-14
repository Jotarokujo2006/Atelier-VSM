from pathlib import Path

from django import forms
from django.conf import settings
from django.contrib.auth.forms import UserCreationForm

from .models import Cartographie, Utilisateur


class InscriptionForm(UserCreationForm):
    class Meta:
        model = Utilisateur
        fields = ("username",)


class CompteForm(UserCreationForm):
    class Meta:
        model = Utilisateur
        fields = ("username", "role")


class EnregistrementForm(forms.Form):
    audio = forms.FileField(label="Enregistrement audio")
    qualite = forms.ChoiceField(label="Qualité de transcription", choices=Cartographie.Qualite.choices,
                                initial=Cartographie.Qualite.EQUILIBREE)

    def clean_audio(self):
        audio = self.cleaned_data["audio"]
        if Path(audio.name).suffix.lower() not in settings.FORMATS_AUDIO:
            raise forms.ValidationError("Format non pris en charge. Formats acceptés : "
                                        + ", ".join(sorted(f.lstrip(".") for f in settings.FORMATS_AUDIO)) + ".")
        if not 0 < audio.size <= settings.TAILLE_MAX_AUDIO:
            raise forms.ValidationError("Choisir un fichier entre 1 octet et 200 Mo.")
        if len(audio.name) > 240:
            raise forms.ValidationError("Nom de fichier trop long.")
        return audio
