from celery import shared_task
from .services import sweep_abandoned_pomodoros


@shared_task(name='productivity.tasks.sweep_pomodoros')
def sweep_pomodoros():
    return sweep_abandoned_pomodoros()
