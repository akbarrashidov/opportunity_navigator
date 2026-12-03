from celery import shared_task

from . import services


@shared_task(name="knowledge.advance_grant_deadlines")
def advance_grant_deadlines():
    return services.advance_grant_deadlines()
