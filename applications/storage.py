from django.conf import settings
from django.core.files.storage import FileSystemStorage

# A distinct storage instance pointed at PROTECTED_MEDIA_ROOT, not
# MEDIA_ROOT — see settings.py. Django's FileSystemStorage.url() would still
# technically compute a URL if base_url isn't set, but nothing ever calls
# .url() on resume fields; downloads only ever go through
# ApplicationResumeDownloadView, which uses .path() to stream the file
# after an authorization check.
protected_storage = FileSystemStorage(location=str(settings.PROTECTED_MEDIA_ROOT))
