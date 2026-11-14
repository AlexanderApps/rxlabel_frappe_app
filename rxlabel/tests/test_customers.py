"""Clients and ERPNext Customers: one person, one Customer (rxlabel.customers)."""

import frappe

from rxlabel import api, customers

from .test_f1 import F1, MANAGER, USER
from .utils import call, ok

NAMES = ("RXL Ama Owusu", "RXL Kojo Asante", "RXL Esi Pos", "RXL Akua Renamed")


class TestCustomers(F1):
    def setUp(self):
        super().setUp()
        for name in frappe.get_all("Customer", filters={"customer_name": ["in", NAMES]}, pluck="name"):
            for c in frappe.get_all("Dynamic Link", filters={"link_doctype": "Customer", "link_name": name,
                                                               "parenttype": "Contact"}, pluck="parent"):
                frappe.delete_doc("Contact", c, ignore_permissions=True, force=True)
            frappe.delete_doc("Customer", name, ignore_permissions=True, force=True)
        frappe.db.commit()

    def customer(self, client_id) -> frappe._dict:
        name = frappe.db.get_value("RxLabel Client", client_id, "customer")
        return frappe.db.get_value("Customer", name, ["name", "customer_name", "mobile_no", "email_id",
                                                      "customer_type"], as_dict=True)

    def test_adding_a_client_makes_or_finds_the_customer(self):
        self.as_(USER)
        a = self.add_client("RXL Ama Owusu", contact="024 412 3456", email="ama@example.com")
        c = self.customer(a)
        self.assertEqual((c.customer_name, c.customer_type, c.mobile_no, c.email_id),
                         ("RXL Ama Owusu", "Individual", "024 412 3456", "ama@example.com"))
        self.assertEqual(ok(api.get_client_by_id, id=a)["customer"], c.name)
        # the same person at another branch, phone typed another way: the same Customer
        self.as_(MANAGER, self.tema)
        b = self.add_client("RXL Ama Owusu", contact="+233244123456")
        self.assertEqual(self.customer(b).name, c.name)
        # same name, another phone: another person
        other = self.add_client("RXL Kojo Asante", contact="0201112222")
        self.assertNotEqual(self.customer(other).name, c.name)

    def test_edits_go_both_ways(self):
        self.as_(USER)
        a = self.add_client("RXL Ama Owusu", contact="0244123456")
        customer = self.customer(a).name
        ok(api.update_client, id=a, name="RXL Akua Renamed", contact="0559998888", email="akua@example.com",
           home_address=None)
        c = self.customer(a)
        self.assertEqual((c.name, c.customer_name, c.mobile_no, c.email_id),
                         (customer, "RXL Akua Renamed", "0559998888", "akua@example.com"))
        ok(api.update_client, id=a, name="RXL Akua Renamed", contact="0559998888", email="k@x", home_address=None)
        self.assertEqual(self.customer(a).email_id, "akua@example.com")  # ERPNext would refuse it: kept
        contact = frappe.db.get_value("Customer", customer, "customer_primary_contact")
        self.assertEqual(frappe.db.get_value("Contact", contact, "mobile_no"), "0559998888")
        # changed in ERPNext (Desk or the POS): the client follows
        frappe.set_user("Administrator")
        doc = frappe.get_doc("Contact", contact)
        next(p for p in doc.phone_nos if p.is_primary_mobile_no).phone = "0207776666"
        doc.save()
        cust = frappe.get_doc("Customer", customer)
        cust.customer_name = "RXL Ama Owusu"
        cust.save()
        frappe.db.commit()
        self.as_(USER)
        self.assertEqual((ok(api.get_client_by_id, id=a)["name"], ok(api.get_client_by_id, id=a)["contact"]),
                         ("RXL Ama Owusu", "0207776666"))

    def test_a_pos_customer_becomes_a_client(self):
        frappe.set_user("Administrator")
        pos = customers.create("RXL Esi Pos", "0246660000", None)  # as POS Next adds one
        frappe.db.commit()
        self.as_(USER)
        found = ok(api.search_customers, text="0246660000")
        self.assertEqual([(r["customer"], r["client_id"]) for r in found], [(pos, None)])
        self.assertEqual([r["customer"] for r in ok(api.search_customers, text="+233 24 666 0000")], [pos])
        self.assertEqual([r["customer"] for r in ok(api.search_customers, text="esi pos")], [pos])
        cid = ok(api.add_client_from_customer, customer=pos)
        self.assertEqual(ok(api.get_client_by_id, id=cid)["contact"], "0246660000")
        self.assertEqual(ok(api.add_client_from_customer, customer=pos), cid)  # once per branch
        self.assertEqual(ok(api.search_customers, text="RXL Esi")[0]["client_id"], cid)
        self.assertEqual(ok(api.search_customers, text="R"), [])  # two characters at least
        self.assertEqual(call(api.add_client_from_customer, customer="Nobody At All")[1]["code"], "NOT_FOUND")
        ok(api.delete_client, id=cid)  # the client goes; the Customer stays
        self.assertTrue(frappe.db.exists("Customer", pos))

    def test_existing_clients_are_linked(self):
        self.as_(USER)
        a = self.add_client("RXL Kojo Asante", contact="0201112222")
        frappe.db.set_value("RxLabel Client", a, "customer", None)
        frappe.db.commit()
        frappe.set_user("Administrator")
        self.assertGreaterEqual(customers.link_existing(), 1)
        self.assertEqual(self.customer(a).customer_name, "RXL Kojo Asante")
        self.as_(USER)
        ok(api.add_client_label, client_id=a, product="ORS")
        self.assertEqual([x["product"] for x in customers.labels_for(self.customer(a).name)], ["ORS"])
