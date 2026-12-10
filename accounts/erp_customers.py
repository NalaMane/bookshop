"""Resolve the ERP customer for a Bookshop checkout."""
from bookshop import erp_client as erp


def erp_customer_for(user):
    """Return the matching ERP customer UUID or create the customer at checkout."""
    email = user.email.strip().lower()
    if not email:
        raise erp.ERPBusinessError("Please add an email address to your profile before ordering.")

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


def erp_link_status(user):
    """Describe the customer link on the profile page without creating a record."""
    if not user.email:
        return "Add your email address so your orders can be linked to your ERP customer account."
    try:
        if erp.is_available():
            if erp.find_customer(user.email):
                return "Your account is linked to your customer account in our ERP (same email)."
            return "Your ERP customer record will be created when you place an order."
    except erp.ERPError:
        pass
    return "The ERP is not reachable right now, so we can't check your ERP customer account."
