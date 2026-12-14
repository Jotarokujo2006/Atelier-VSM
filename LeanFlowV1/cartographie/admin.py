from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import Cartographie, Utilisateur


@admin.register(Utilisateur)
class UtilisateurAdmin(UserAdmin):
    list_display = ("username", "role", "is_active", "last_login", "date_joined")
    list_filter = ("role", "is_active")
    fieldsets = UserAdmin.fieldsets + (("Atelier VSM", {"fields": ("role",)}),)
    add_fieldsets = UserAdmin.add_fieldsets + (("Atelier VSM", {"fields": ("role",)}),)


@admin.register(Cartographie)
class CartographieAdmin(admin.ModelAdmin):
    list_display = ("titre", "proprietaire", "qualite", "etat", "cree")
    list_filter = ("etat", "qualite")
    search_fields = ("nom", "proprietaire__username")
    readonly_fields = ("id", "cree", "modifie", "revision", "transcription", "notes", "erreur")
