from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "Atelier VSM · Administration"
admin.site.site_title = "Atelier VSM"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("cartographie.urls")),
]
