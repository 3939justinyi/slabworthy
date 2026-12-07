from django.apps import apps
from django.core.files.uploadedfile import InMemoryUploadedFile, SimpleUploadedFile
from django.core.management import call_command


def test_cards_app_is_installed():
    assert apps.is_installed("cards")


def test_django_system_checks_pass():
    call_command("check")


def test_large_upload_stays_in_memory(rf):
    # 3 MB is above Django's default 2.5 MB cutoff for writing to a temp file.
    photo = SimpleUploadedFile("card.jpg", b"x" * (3 * 1024 * 1024))

    request = rf.post("/", {"photo": photo})

    assert isinstance(request.FILES["photo"], InMemoryUploadedFile)
