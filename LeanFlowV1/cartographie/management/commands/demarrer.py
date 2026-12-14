"""Lance Atelier VSM : serveur web local + file de transcription, sans dépendance supplémentaire."""
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

from django.contrib.staticfiles.handlers import StaticFilesHandler
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.core.wsgi import get_wsgi_application

from cartographie.traitement import demarrer_file


class Serveur(ThreadingMixIn, WSGIServer):
    daemon_threads = True


class Journal(WSGIRequestHandler):
    def log_message(self, format, *args):
        if not self.path.startswith(("/static/", "/api/cartes/")):
            super().log_message(format, *args)


class Command(BaseCommand):
    help = "Démarre Atelier VSM sur http://127.0.0.1:<port>/ avec la file de transcription."

    def add_arguments(self, parser):
        parser.add_argument("--port", type=int, default=8010)

    def handle(self, *args, port, **options):
        call_command("migrate", interactive=False, verbosity=0)
        demarrer_file()
        with make_server("127.0.0.1", port, StaticFilesHandler(get_wsgi_application()),
                         server_class=Serveur, handler_class=Journal) as serveur:
            self.stdout.write(f"Atelier VSM · http://127.0.0.1:{port}/  (Ctrl+C pour arrêter)")
            try:
                serveur.serve_forever()
            except KeyboardInterrupt:
                pass
