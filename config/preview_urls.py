from django.urls import path

from core.preview_views import (
    serve_preview_asset,
)


urlpatterns = [

    path(
        "p/<str:token>/<str:version>/<path:asset>",
        serve_preview_asset,
        name="serve_preview_asset",
    ),

]