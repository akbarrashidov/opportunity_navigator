from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.students import api as sapi

from . import api

router = DefaultRouter()
router.register("countries", api.CountryViewSet)
router.register("universities", api.UniversityViewSet)
router.register("grants", api.GrantViewSet)

urlpatterns = [
    path("", include(router.urls)),
    path("compare/", api.compare_countries),
    path("match/", api.match),
    path("meta/", api.meta),
    path("chat/", api.chat),
    path("auth/start/", sapi.auth_start),
    path("auth/poll/", sapi.auth_poll),
    path("auth/logout/", sapi.auth_logout),
    path("me/", sapi.me),
    path("me/plans/", sapi.add_plan),
    path("me/plans/<int:pk>/", sapi.plan_item),
    path("me/steps/<int:pk>/", sapi.step_item),
    path("me/buy-limit/", sapi.buy_limit),
]
