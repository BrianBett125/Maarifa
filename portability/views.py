from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.files.storage import default_storage
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET

from core.config import feature_enabled
from . import formats
from .forms import ExportForm, ImportConfirmForm, ImportUploadForm
from .models import ExportJob, ImportJob
from .services import apply_import, create_import_preview
from .tasks import build_export_task


def _enabled(request, flag):
    if not feature_enabled(flag, user=request.user):
        raise Http404


def _flagged(flag):
    def decorate(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            _enabled(request, flag)
            return view(request, *args, **kwargs)
        return wrapped
    return decorate


@login_required
@_flagged('exports')
def exports_home(request):
    if request.method == 'POST':
        form = ExportForm(request.POST, user=request.user)
        if form.is_valid():
            scope = {'kind': 'all'}
            if form.cleaned_data['scope'] == 'topic':
                scope = {'kind': 'topic', 'topic_id': form.cleaned_data['topic'].pk}
            job = ExportJob.objects.create(user=request.user, format=form.cleaned_data['format'], scope=scope)
            try:
                build_export_task.delay(job.pk)
            except Exception:
                job.status = ExportJob.Status.FAILED
                job.error_code = 'queue_unavailable'
                job.save(update_fields=['status', 'error_code'])
                messages.error(request, _('The export queue is unavailable. Please try again later.'))
            else:
                messages.success(request, _('Your export has been queued.'))
            return redirect('portability:exports')
    else:
        form = ExportForm(user=request.user)
    jobs = ExportJob.objects.filter(user=request.user)[:20]
    for job in jobs:
        job.is_download_ready = (job.status == ExportJob.Status.READY and job.expires_at
                                 and job.expires_at > timezone.now())
        job.download_url = None
    for job in jobs:
        if job.is_download_ready:
            token = signing.dumps({'job': job.pk, 'user': request.user.pk}, salt='portability.export')
            job.download_url = reverse('portability:export_download', kwargs={'token': token})
    return render(request, 'portability/exports.html', {'form': form, 'jobs': jobs})


@login_required
@_flagged('exports')
@require_GET
def export_status(request, job_id):
    job = get_object_or_404(ExportJob, pk=job_id, user=request.user)
    download_url = None
    if job.status == ExportJob.Status.READY and job.expires_at and job.expires_at > timezone.now():
        token = signing.dumps({'job': job.pk, 'user': request.user.pk}, salt='portability.export')
        download_url = reverse('portability:export_download', kwargs={'token': token})
    template = ('portability/fragments/_export_status.html' if request.headers.get('HX-Request') == 'true'
                else 'portability/fragments/export_status.html')
    return render(request, template, {'job': job, 'download_url': download_url})


@require_GET
def export_download(request, token):
    try:
        payload = signing.loads(token, salt='portability.export')
        job = ExportJob.objects.get(pk=payload['job'], user_id=payload['user'])
    except (signing.BadSignature, KeyError, TypeError, ValueError, ExportJob.DoesNotExist) as exc:
        raise Http404 from exc
    if (not feature_enabled('exports', user=job.user) or job.status != ExportJob.Status.READY
            or not job.file_key or not job.expires_at
            or job.expires_at <= timezone.now()):
        raise Http404
    try:
        source = default_storage.open(job.file_key, 'rb')
    except (FileNotFoundError, OSError) as exc:
        raise Http404 from exc
    extension = job.file_key.rsplit('.', 1)[-1]
    content_type = {'json': 'application/json', 'zip': 'application/zip', 'pdf': 'application/pdf'}.get(extension, 'application/octet-stream')
    return FileResponse(source, as_attachment=True, filename=f'maarifa-export-{job.pk}.{extension}', content_type=content_type)


@login_required
@_flagged('imports')
def imports_home(request):
    if request.method == 'POST':
        form = ImportUploadForm(request.POST, request.FILES)
        if form.is_valid():
            try:
                job = create_import_preview(request.user, form.cleaned_data['file'])
            except formats.ImportFormatError as exc:
                form.add_error('file', str(exc))
            else:
                messages.info(request, _('Preview is ready. No learner data has been changed.'))
                return redirect('portability:import_preview', job_id=job.pk)
    else:
        form = ImportUploadForm()
    jobs = ImportJob.objects.filter(user=request.user)[:20]
    return render(request, 'portability/imports.html', {'form': form, 'jobs': jobs})


@login_required
@_flagged('imports')
def import_preview(request, job_id):
    job = get_object_or_404(ImportJob, pk=job_id, user=request.user)
    form = ImportConfirmForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        try:
            job = apply_import(job, form.cleaned_data['duplicate_strategy'])
        except (formats.ImportFormatError, ValueError) as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, _('Import completed.'))
            return redirect('portability:import_preview', job_id=job.pk)
    return render(request, 'portability/import_preview.html', {'job': job, 'form': form})
