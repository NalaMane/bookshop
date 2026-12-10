import re

from django import forms
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm, UserCreationForm
from django.contrib.auth.models import User

from .models import Profile


NAME_PATTERN = re.compile(r"^[^\W\d_]+([ '\-][^\W\d_]+)*$")  # letters (incl. ä, ë, ç), space, - and '
POSTAL_CODE_PATTERN = re.compile(r"^\d{5}$")  # German postal code: exactly 5 digits
# City: letters, spaces, - . ( ) e.g. "Aachen", "Frankfurt am Main", "Halle (Saale)"
CITY_PATTERN = re.compile(r"^[^\W\d_][^\W\d_ .\-()]*([ .\-]+\(?[^\W\d_]+\)?)*\.?$")


def validate_name(value):
    value = value.strip()
    if not NAME_PATTERN.match(value):
        raise forms.ValidationError("Please use letters only (spaces, - and ' are allowed).")
    return value


def validate_street(value):
    value = " ".join(value.split())
    if not any(char.isalpha() for char in value):
        raise forms.ValidationError("Please enter the street name.")
    return value


def validate_city(value):
    value = " ".join(value.split())
    if len(value) < 2 or not CITY_PATTERN.match(value):
        raise forms.ValidationError("Please enter a valid city name (letters only), e.g. Aachen.")
    return value


class AddressFieldsMixin:
    """Validate shared registration and profile address fields."""

    def clean_street(self):
        return validate_street(self.cleaned_data["street"])

    def clean_country(self):
        country = self.cleaned_data["country"].upper()
        if not re.fullmatch(r"[A-Z]{2}", country):
            raise forms.ValidationError("Enter a two-letter country code, e.g. DE for Germany.")
        return country

    def clean(self):
        cleaned_data = super().clean()
        postal_code = cleaned_data.get("postal_code")
        if postal_code and cleaned_data.get("country") == "DE":
            if not POSTAL_CODE_PATTERN.fullmatch(postal_code) or postal_code == "00000":
                self.add_error("postal_code", "Please enter a valid 5-digit German postal code, e.g. 52066.")
        return cleaned_data

    def clean_city(self):
        return validate_city(self.cleaned_data["city"])


class NameFieldsMixin:
    """First and last name: letters only, trimmed."""

    def clean_first_name(self):
        return validate_name(self.cleaned_data["first_name"])

    def clean_last_name(self):
        return validate_name(self.cleaned_data["last_name"])


class BootstrapFormMixin:
    """Gives every field the Bootstrap 'form-control' look."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "form-control")


class UniqueEmailMixin:
    """Email identifies a customer, so two accounts may not share one (case-insensitive)."""

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        taken = User.objects.filter(email__iexact=email)
        if self.instance.pk:  # editing an existing user: ignore their own email
            taken = taken.exclude(pk=self.instance.pk)
        if taken.exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email


class RegisterForm(BootstrapFormMixin, NameFieldsMixin, UniqueEmailMixin, AddressFieldsMixin, UserCreationForm):
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150)
    email = forms.EmailField()
    street = forms.CharField(max_length=200)
    house_number = forms.CharField(label="House number", max_length=10)
    postal_code = forms.CharField(label="Postal code", max_length=10)
    city = forms.CharField(max_length=100)
    country = forms.CharField(max_length=2, help_text="Two-letter country code, e.g. DE for Germany.")

    field_order = ["username", "first_name", "last_name", "email",
                   "street", "house_number", "postal_code", "city", "country", "password1", "password2"]

    class Meta:
        model = User
        fields = ["username", "first_name", "last_name", "email"]

    def save(self, commit=True):
        user = super().save(commit=commit)
        if commit:
            profile = user.profile
            for field in AddressForm.Meta.fields:
                setattr(profile, field, self.cleaned_data[field])
            profile.save()
        return user


class UserUpdateForm(BootstrapFormMixin, NameFieldsMixin, UniqueEmailMixin, forms.ModelForm):
    class Meta:
        model = User
        fields = ["first_name", "last_name", "email"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("first_name", "last_name", "email"):
            self.fields[name].required = True


class AddressForm(BootstrapFormMixin, AddressFieldsMixin, forms.ModelForm):
    """Edit the customer's shipping address."""

    class Meta:
        model = Profile
        fields = ["street", "house_number", "postal_code", "city", "country"]
        help_texts = {"country": "Two-letter country code, e.g. DE for Germany."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.required = True


class LoginForm(BootstrapFormMixin, AuthenticationForm):
    pass


class StyledPasswordChangeForm(BootstrapFormMixin, PasswordChangeForm):
    pass
