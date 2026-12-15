SECRET_KEY = "example-only"
INSTALLED_APPS = ["loans"]
DATABASES = {
    "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": "example.sqlite3"}
}
ROOT_URLCONF = "urls"
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
