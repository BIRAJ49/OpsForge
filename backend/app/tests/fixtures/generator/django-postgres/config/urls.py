from django.db import connection
from django.http import HttpResponse
from django.urls import path


def health(_request):
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return HttpResponse("ok")


urlpatterns = [path("health", health)]
