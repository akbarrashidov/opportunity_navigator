from django.apps import AppConfig


class KnowledgeConfig(AppConfig):
    name = "apps.knowledge"
    label = "knowledge"
    verbose_name = "Bilimlar bazasi"

    def ready(self):
        from . import signals  # noqa: F401
