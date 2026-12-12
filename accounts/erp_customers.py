"""Resolve the ERP customer for a Bookshop account."""
import logging

from django.core.exceptions import ValidationError
from django.core.validators import validate_email

from bookshop import erp_client as erp

logger = logging.getLogger(__name__)


def erp_customer_for(user):
    """Return the matching ERP customer UUID or create the customer."""
    email = user.email.strip().lower()
    try:
        validate_email(email)
    except ValidationError as error:
        raise erp.ERPBusinessError("Please add a valid email address to your profile.") from error

    profile = user.profile
    address = {
        "street": profile.street[:50],
        "houseNumber": profile.house_number,
        "postalCode": profile.postal_code,
        "city": profile.city[:100],
    }
    if profile.country:
        address["country_code"] = profile.country

    customer = erp.find_customer_record(email)
    if customer:
        # A saved country indicates the profile has been completed in the new form.
        if profile.country:
            erp.update_customer_address(customer, address)
        return customer["customerID"]

    return erp.create_customer(
        email,
        user.get_full_name() or user.get_username(),
        address,
    )


def sync_erp_customer(user):
    """Try to provision the ERP customer while allowing the shop to run offline."""
    try:
        erp_customer_for(user)
    except erp.ERPError as error:
        logger.warning("ERP customer sync failed for Bookshop user %s: %s", user.pk, error)


def erp_link_status(user):
    """Describe the customer link on the profile page without creating a record."""
    if not user.email:
        return "Add your email address so your orders can be linked to your ERP customer account."
    try:
        if erp.is_available():
            if erp.find_customer(user.email):
                return "Your account is linked to your customer account in our ERP (same email)."
            return "Bookshop will create your ERP customer record when you sign in or place an order."
    except erp.ERPError:
        pass
    return "The ERP is not reachable right now, so we can't check your ERP customer account."
