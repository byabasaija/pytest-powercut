from django.db import models


class Alert(models.Model):
    fired = models.BooleanField(default=False)


class Notification(models.Model):
    """An alert in a person's inbox."""

    alert = models.ForeignKey(Alert, on_delete=models.CASCADE)


class Subscriber(models.Model):
    phone = models.CharField(max_length=20)


class Digest(models.Model):
    day = models.DateField(unique=True)


class Delivery(models.Model):
    """A daily summary the SMS provider accepted for one subscriber."""

    day = models.DateField()
    phone = models.CharField(max_length=20)

    class Meta:
        unique_together = [("day", "phone")]
