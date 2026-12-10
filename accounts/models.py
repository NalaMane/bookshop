import re

from django.conf import settings
from django.db import models
from django.db.models.signals import post_save
from django.dispatch import receiver

# "Bayernallee 11, 52066 Aachen" or "Bayernallee 11\n52066 Aachen" -> street / postal code / city
_ADDRESS_TEXT = re.compile(r"^(?P<street>.+?)[\s,]+(?P<postal_code>\d{5})\s+(?P<city>.+)$", re.DOTALL)
_STREET_WITH_NUMBER = re.compile(
    r"(?P<street>.+?)\s+(?P<number>\d{1,4}\s?[a-zA-Z]?(?:\s?[-/]\s?\d{1,4}\s?[a-zA-Z]?)?)"
)


def split_street_number(value):
    match = _STREET_WITH_NUMBER.fullmatch(value.strip())
    if match and len(match["number"]) <= 10:
        return match["street"].strip(), match["number"]
    return value, ""


def split_address(text):
    """Split a one-text address into (street, postal_code, city). Falls back to putting everything in street."""
    text = (text or "").strip()
    match = _ADDRESS_TEXT.match(text)
    if match:
        return tuple(" ".join(match.group(part).split()) for part in ("street", "postal_code", "city"))
    return " ".join(text.split()), "", ""


class Profile(models.Model):
    """Extra customer data. Name and email live on Django's built-in User
    (first_name, last_name, email). Purchase history = user.orders (see orders app).
    Address fields are stored separately and composed for shipping."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    street = models.CharField(max_length=200, blank=True)
    house_number = models.CharField("House number", max_length=10, blank=True, default="", db_default="")
    postal_code = models.CharField("Postal code", max_length=10, blank=True)
    city = models.CharField(max_length=100, blank=True)
    country = models.CharField(max_length=2, blank=True, default="", db_default="")

    def __str__(self):
        return f"Profile of {self.user.username}"

    @property
    def address(self):
        """Full address as text, e.g. for the shipping address of an order:
        'Bayernallee 11\\n52066 Aachen'. Empty string if no address is set."""
        first_line = " ".join(part for part in (self.street, self.house_number) if part)
        second_line = " ".join(part for part in (self.postal_code, self.city) if part)
        return "\n".join(line for line in (first_line, second_line, self.country) if line)

    @address.setter
    def address(self, text):
        """Still allows profile.address = "Street 1, 12345 City" (used by orders tests and seed_demo)."""
        street, self.postal_code, self.city = split_address(text)
        self.street, self.house_number = split_street_number(street)


@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def create_profile(sender, instance, created, **kwargs):
    """Every new user automatically gets an empty profile."""
    if created:
        Profile.objects.create(user=instance)
