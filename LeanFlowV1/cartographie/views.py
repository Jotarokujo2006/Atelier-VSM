import json

from django.contrib import messages
from django.contrib.auth import login, update_session_auth_hash
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.core.cache import cache
from django.db.models import Count
from django.http import Http404, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from . import traitement
from .forms import CompteForm, EnregistrementForm, InscriptionForm
from .models import Cartographie

TENTATIVES_MAX, FENETRE_S = 15, 300


class ConnexionView(auth_views.LoginView):
    template_name = "cartographie/connexion.html"
    redirect_authenticated_user = True

    def post(self, request, *args, **kwargs):
        cle = "connexion:" + request.META.get("REMOTE_ADDR", "")
        tentatives = cache.get(cle, 0) + 1
        cache.set(cle, tentatives, FENETRE_S)
        if tentatives > TENTATIVES_MAX:
            form = self.get_form()
            form.add_error(None, "Trop de tentatives. Réessayer dans cinq minutes.")
            return self.form_invalid(form)
        reponse = super().post(request, *args, **kwargs)
        if request.user.is_authenticated:
            cache.delete(cle)
        return reponse


@require_http_methods(["GET", "POST"])
def inscription(request):
    if request.user.is_authenticated:
        return redirect("projets")
    form = InscriptionForm(request.POST or None)
    if form.is_valid():
        login(request, form.save())
        messages.success(request, "Compte créé. Le rôle Lecteur permet de consulter les cartes validées.")
        return redirect("projets")
    return render(request, "cartographie/inscription.html", {"form": form})


def visible(request, pk):
    carte = get_object_or_404(Cartographie.objects.visibles_par(request.user), pk=pk)
    return carte, carte.modifiable_par(request.user)


@login_required
@require_http_methods(["GET", "POST"])
def projets(request):
    form = EnregistrementForm(request.POST or None, request.FILES or None)
    if request.method == "POST":
        if not request.user.peut_transcrire:
            return HttpResponseForbidden("Un compte analyste est nécessaire.")
        if form.is_valid():
            audio = form.cleaned_data["audio"]
            carte = Cartographie(proprietaire=request.user, nom=audio.name.replace("\\", "/").rsplit("/", 1)[-1],
                                 qualite=form.cleaned_data["qualite"])
            carte.audio.save(audio.name, audio, save=False)
            carte.save()
            traitement.reveil.set()
            messages.success(request, f"« {carte.nom} » est en file de transcription. Le brouillon apparaîtra ici dès qu’il sera prêt.")
            return redirect("projets")
    cartes = Cartographie.objects.visibles_par(request.user).select_related("proprietaire")
    filtre = request.GET.get("etat", "")
    comptes = dict(cartes.values_list("etat").annotate(n=Count("pk")))
    resume = {
        "total": sum(comptes.values()),
        "en_cours": sum(comptes.get(e, 0) for e in Cartographie.EN_COURS),
        "brouillon": comptes.get(Cartographie.Etat.BROUILLON, 0),
        "valide": comptes.get(Cartographie.Etat.VALIDE, 0),
        "erreur": comptes.get(Cartographie.Etat.ERREUR, 0),
    }
    if filtre == "en_cours":
        cartes = cartes.filter(etat__in=Cartographie.EN_COURS)
    elif filtre in Cartographie.Etat.values:
        cartes = cartes.filter(etat=filtre)
    else:
        filtre = ""
    return render(request, "cartographie/projets.html", {
        "form": form, "cartes": cartes, "resume": resume, "filtre": filtre,
        "attente": any(c.en_cours for c in cartes),
    })


@login_required
@require_POST
def relancer(request, pk):
    carte, modifiable = visible(request, pk)
    if not modifiable:
        raise Http404
    if Cartographie.objects.filter(pk=carte.pk, etat=Cartographie.Etat.ERREUR).exclude(audio="").update(
            etat=Cartographie.Etat.ATTENTE, erreur=""):
        traitement.reveil.set()
        messages.success(request, f"« {carte.titre} » est relancée.")
    else:
        messages.error(request, "Ce traitement ne peut pas être relancé.")
    return redirect("projets")


@login_required
@require_POST
def supprimer(request, pk):
    carte, modifiable = visible(request, pk)
    # Condition dans la requête : la file peut prendre la carte entre la lecture et la suppression.
    if not modifiable or not Cartographie.objects.filter(pk=carte.pk).exclude(etat=Cartographie.Etat.TRANSCRIPTION).delete()[0]:
        messages.error(request, "Cette cartographie ne peut pas être supprimée maintenant.")
        return redirect("projets")
    carte.supprimer_audio()
    messages.success(request, f"« {carte.titre} » a été supprimée.")
    return redirect("projets")


@login_required
@require_GET
def editeur(request, pk):
    carte, modifiable = visible(request, pk)
    if not carte.projet:
        raise Http404("Carte indisponible.")
    return render(request, "cartographie/carte.html", {"carte": carte, "modifiable": modifiable})


@login_required
@require_http_methods(["GET", "POST"])
def parametres(request):
    mot_de_passe = PasswordChangeForm(request.user, request.POST if "mot_de_passe" in request.POST else None)
    compte = CompteForm(request.POST if "compte" in request.POST else None)
    if mot_de_passe.is_bound and mot_de_passe.is_valid():
        update_session_auth_hash(request, mot_de_passe.save())
        messages.success(request, "Mot de passe modifié.")
        return redirect("parametres")
    if compte.is_bound:
        if not request.user.est_admin:
            return HttpResponseForbidden("Compte administrateur requis.")
        if compte.is_valid():
            nouveau = compte.save()
            messages.success(request, f"Compte « {nouveau.username} » créé ({nouveau.get_role_display()}).")
            return redirect("parametres")
    return render(request, "cartographie/parametres.html", {"mot_de_passe": mot_de_passe, "compte": compte})


# API JSON utilisée par l'éditeur de carte et le suivi de la file.

def api_connexion_requise(vue):
    def enveloppe(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse({"error": "Veuillez vous connecter."}, status=401)
        return vue(request, *args, **kwargs)
    return enveloppe


@api_connexion_requise
@require_GET
def api_etats(request):
    return JsonResponse({str(pk): etat for pk, etat in Cartographie.objects.visibles_par(request.user).values_list("pk", "etat")})


@api_connexion_requise
@require_http_methods(["GET", "POST"])
def api_carte(request, pk):
    try:
        carte, modifiable = visible(request, pk)
    except Http404:
        return JsonResponse({"error": "Projet introuvable."}, status=404)
    if request.method == "GET":
        return JsonResponse({"state": carte.etat, "editable": modifiable, "revision": carte.revision, "project": carte.projet,
                             "transcript": carte.transcription if modifiable else "",
                             "notes": carte.notes if modifiable else []})
    if not modifiable:
        return JsonResponse({"error": "Modification non autorisée."}, status=403)
    try:
        data = json.loads(request.body)
        approuve, revision = data["approved"], data["revision"]
        if type(approuve) is not bool or type(revision) is not int:
            raise ValueError
        traitement.verifier_projet(data.get("project"), approuve)
    except traitement.ProjetInvalide as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    except (ValueError, KeyError, TypeError):
        return JsonResponse({"error": "Version ou statut invalide."}, status=400)
    mis_a_jour = Cartographie.objects.filter(
        pk=carte.pk, revision=revision, etat__in=[Cartographie.Etat.BROUILLON, Cartographie.Etat.VALIDE]
    ).update(projet=data["project"], revision=revision + 1,
             etat=Cartographie.Etat.VALIDE if approuve else Cartographie.Etat.BROUILLON)
    if not mis_a_jour:
        return JsonResponse({"error": "Une autre version a été enregistrée. Exporte ton JSON puis recharge la page."}, status=409)
    return JsonResponse({"revision": revision + 1})
