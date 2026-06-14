from pathlib import Path
import os

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "django-insecure-gjd@kf%fcc92nkfbzvc%*dba&6kgi&(l2o%sb^4s_swm(dd9k$")
DEBUG = True
ALLOWED_HOSTS = ["*"]

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.staticfiles",
    "rest_framework",
    "api",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "fuel_route.urls"

TEMPLATES = []

WSGI_APPLICATION = "fuel_route.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_TZ = True

STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
}

# Geocoded stations data file
STATIONS_JSON = BASE_DIR / "api" / "stations_geocoded.json"

# OSRM – open source routing, completely free, no API key required
OSRM_BASE_URL = "http://router.project-osrm.org"

# Nominatim – free geocoding for user input addresses
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
