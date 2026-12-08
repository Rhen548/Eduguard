
from django.urls import include, path
from django.shortcuts import redirect


def legacy_admin(request, legacy_path=None):
    return redirect("academic:administration")


urlpatterns = [
    path("admin/", legacy_admin),
    path("admin/<path:legacy_path>", legacy_admin),
    path("", include("apps.academic.urls")),
]
