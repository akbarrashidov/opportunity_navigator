from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "Opportunity Navigator — moderatsiya"
admin.site.site_title = "Opportunity Navigator"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("apps.knowledge.urls")),
]
