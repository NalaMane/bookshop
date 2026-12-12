"""Lab 3 – tests for the ERP customer lookup (owner: Ami). The ERP is mocked, no `cds watch` needed.

Run: python manage.py test accounts
"""
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase

from bookshop import erp_client as erp

from .erp_customers import erp_customer_for, erp_link_status


class ERPCustomerTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("anna", "Anna@Example.com", "pw-12345!")

    @mock.patch.object(erp, "find_customer_record", return_value={"customerID": "uuid-anna"})
    def test_found_by_email(self, find_customer):
        self.assertEqual(erp_customer_for(self.user), "uuid-anna")
        find_customer.assert_called_once_with("anna@example.com")

    @mock.patch.object(erp, "create_customer", return_value="new-erp-customer")
    @mock.patch.object(erp, "find_customer_record", return_value=None)
    def test_not_in_erp_creates_customer_from_profile(self, _, create_customer):
        self.user.first_name = "Anna"
        self.user.last_name = "Example"
        self.user.profile.address = "Main Street 1, 52062 Aachen"
        self.user.profile.country = "DE"
        self.assertEqual(erp_customer_for(self.user), "new-erp-customer")
        create_customer.assert_called_once_with(
            "anna@example.com",
            "Anna Example",
            {"street": "Main Street", "houseNumber": "1", "postalCode": "52062", "city": "Aachen", "country_code": "DE"},
        )

    @mock.patch.object(erp, "update_customer_address")
    @mock.patch.object(erp, "find_customer_record", return_value={"customerID": "uuid-anna"})
    def test_existing_customer_address_is_synced_at_checkout(self, _, update_address):
        self.user.profile.address = "Main Street 9a, 52062 Aachen"
        self.user.profile.country = "DE"
        self.assertEqual(erp_customer_for(self.user), "uuid-anna")
        update_address.assert_called_once_with(
            {"customerID": "uuid-anna"},
            {"street": "Main Street", "houseNumber": "9a", "postalCode": "52062", "city": "Aachen", "country_code": "DE"},
        )

    @mock.patch.object(erp, "find_customer_record", side_effect=erp.ERPUnavailable("down"))
    def test_erp_down_is_passed_on_to_checkout(self, _):
        with self.assertRaises(erp.ERPError):
            erp_customer_for(self.user)

    def test_lookup_ignores_upper_and_lower_case(self):
        customers = [{"customerID": "uuid-anna", "email": "anna@example.com"}]
        with mock.patch.object(erp, "get_customers", return_value=customers):
            self.assertEqual(erp_customer_for(self.user), "uuid-anna")


class ProfileERPStatusTests(TestCase):
    """The profile page shows the ERP link and still works when the ERP is down."""

    def setUp(self):
        self.user = User.objects.create_user("anna", "anna@example.com", "pw-12345!")
        self.client.force_login(self.user)
        patcher = mock.patch.object(erp, "is_available", return_value=True)
        self.is_available = patcher.start()
        self.addCleanup(patcher.stop)

    def profile_text(self):
        response = self.client.get("/accounts/profile/")
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    @mock.patch.object(erp, "find_customer", return_value="uuid-anna")
    def test_linked(self, _):
        self.assertIn("linked to your customer account in our ERP", self.profile_text())

    @mock.patch.object(erp, "find_customer", return_value=None)
    @mock.patch.object(erp, "create_customer")
    def test_not_linked(self, create_customer, _):
        self.assertIn("create your ERP customer record when you sign in or place an order", self.profile_text())
        create_customer.assert_not_called()

    def test_erp_down(self):
        self.is_available.return_value = False
        with mock.patch.object(erp, "find_customer") as find_customer:
            self.assertIn("ERP is not reachable right now", self.profile_text())
        find_customer.assert_not_called()  # no slow retries when the ERP is down

    def test_no_email(self):
        self.user.email = ""
        self.user.save()
        self.assertEqual(erp_link_status(self.user)[:21], "Add your email addres")
