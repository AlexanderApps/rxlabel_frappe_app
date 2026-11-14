"""RxLabel clients and ERPNext Customers: one person, one Customer.

Each RxLabel Client links to a Customer (`customer`). Adding or editing a client
finds the Customer (same name and phone) or makes one, and keeps the Customer's name,
phone and email in step; editing the Customer in ERPNext (or at the POS) updates its
clients. The client list stays per branch; the Customer is the company's, so a
patient added at the POS, or at another branch, can be picked up as a client.

Other apps read a person's saved labels through the link (labels_for).
"""

from __future__ import annotations

import re

import frappe

CLIENT = "RxLabel Client"
CLIENT_LABEL = "RxLabel Client Label"


def _digits(phone: str | None) -> str:
    """The last 9 digits: 024 412 3456, +233 24 412 3456 and 0244123456 are the same."""
    return re.sub(r"\D", "", phone or "")[-9:]


def _email(value: str | None) -> str | None:
    """An email ERPNext accepts, else None (RxLabel keeps what was typed; the Customer
    doesn't get an address it would refuse)."""
    return frappe.utils.validate_email_address(value or "") or None


def same_phone(a: str | None, b: str | None) -> bool:
    return bool(_digits(a)) and _digits(a) == _digits(b)


def find(name: str, contact: str | None) -> str | None:
    """The Customer for this person: an Individual with this name and phone. With no
    phone given, the only one with this name, if they have no phone either."""
    rows = frappe.get_all(
        "Customer",
        filters={"customer_name": name, "customer_type": "Individual", "disabled": 0},
        fields=["name", "mobile_no"],
        order_by="creation asc",
    )
    if _digits(contact):
        return next((r.name for r in rows if same_phone(r.mobile_no, contact)), None)
    if len(rows) == 1 and not _digits(rows[0].mobile_no):
        return rows[0].name
    return None


def _default(single: str, field: str, doctype: str, root: str) -> str:
    value = frappe.db.get_single_value(single, field)
    if value and frappe.db.exists(doctype, value):
        return value
    leaf = frappe.db.get_value(doctype, {"is_group": 0}, "name", order_by="lft asc")
    return leaf or root


def create(name: str, contact: str | None, email: str | None) -> str:
    """A new Individual Customer; ERPNext makes its contact from the phone and email."""
    doc = frappe.get_doc(
        {
            "doctype": "Customer",
            "customer_name": name,
            "customer_type": "Individual",
            "customer_group": _default("Selling Settings", "customer_group", "Customer Group", "All Customer Groups"),
            "territory": _default("Selling Settings", "territory", "Territory", "All Territories"),
            "mobile_no": contact or None,
            "email_id": _email(email),
        }
    )
    doc.flags.from_rxlabel = True
    doc.insert(ignore_permissions=True)
    return doc.name


def ensure(name: str, contact: str | None, email: str | None) -> str | None:
    """The Customer for a client: found, else made. None where ERPNext can't take
    customers yet (setup not finished); the link is made at the next edit."""
    if not frappe.db.exists("DocType", "Customer") or not frappe.db.get_value("Customer Group", {}, "name"):
        return None
    return find(name, contact) or create(name, contact, email)


def update(customer: str, name: str, contact: str | None, email: str | None) -> None:
    """Put a client's name, phone and email on its Customer (and the Customer's contact)."""
    c = frappe.db.get_value(
        "Customer", customer, ["customer_name", "customer_primary_contact", "mobile_no", "email_id"], as_dict=True
    )
    if not c:
        return
    email = _email(email)
    if c.customer_name != name:
        frappe.db.set_value("Customer", customer, "customer_name", name)
    phone_changed = bool(contact) and not same_phone(c.mobile_no, contact)
    email_changed = bool(email) and (c.email_id or "").lower() != email.lower()
    if not (phone_changed or email_changed):
        return
    if not c.customer_primary_contact:
        # no contact yet: saving the Customer with them makes one (Customer.on_update)
        doc = frappe.get_doc("Customer", customer)
        doc.mobile_no, doc.email_id = contact or doc.mobile_no, email or doc.email_id
        doc.flags.from_rxlabel = True
        doc.save(ignore_permissions=True)
        return
    person = frappe.get_doc("Contact", c.customer_primary_contact)
    if phone_changed:
        row = next((p for p in person.phone_nos if p.is_primary_mobile_no), None)
        if row:
            row.phone = contact
        else:
            person.add_phone(contact, is_primary_mobile_no=True)
    if email_changed:
        row = next((e for e in person.email_ids if e.is_primary), None)
        if row:
            row.email_id = email
        else:
            person.add_email(email, is_primary=True)
    person.flags.from_rxlabel = True
    person.save(ignore_permissions=True)
    values = {"mobile_no": person.mobile_no or contact, "email_id": person.email_id or email}
    frappe.db.set_value("Customer", customer, values, update_modified=False)


def details(customer: str) -> dict | None:
    """A Customer as RxLabel client details: name, phone, email, home address."""
    c = frappe.db.get_value(
        "Customer",
        customer,
        ["name", "customer_name", "customer_type", "mobile_no", "email_id", "primary_address", "disabled"],
        as_dict=True,
    )
    if not c or c.customer_type != "Individual" or c.disabled:
        return None
    address = re.sub(r"<br\s*/?>", "\n", c.primary_address or "").strip() or None
    return {"customer": c.name, "name": c.customer_name, "contact": c.mobile_no, "email": c.email_id,
            "home_address": address}


def search(text: str, branch: str, limit: int = 10) -> list[dict]:
    """Individual Customers whose name or phone matches, with their client id at
    this branch when they are one already."""
    text = (text or "").strip()
    if len(text) < 2:
        return []
    like = f"%{text}%"
    rows = frappe.get_all(
        "Customer",
        filters={"customer_type": "Individual", "disabled": 0},
        or_filters={"customer_name": ["like", like], "mobile_no": ["like", like], "name": ["like", like]},
        fields=["name", "customer_name", "mobile_no"],
        order_by="customer_name asc",
        limit_page_length=limit,
    )
    if digits := _digits(text):
        if len(digits) >= 6:  # a phone typed another way (+233..., spaces)
            seen = {r.name for r in rows}
            for r in frappe.get_all(
                "Customer",
                filters={"customer_type": "Individual", "disabled": 0, "mobile_no": ["like", f"%{digits[-6:]}%"]},
                fields=["name", "customer_name", "mobile_no"],
                limit_page_length=limit,
            ):
                if r.name not in seen and _digits(r.mobile_no).endswith(digits):
                    rows.append(r)
    clients = dict(
        frappe.get_all(
            CLIENT,
            filters={"branch": branch, "customer": ["in", [r.name for r in rows] or [""]]},
            fields=["customer", "name"],
            as_list=True,
        )
    )
    return [
        {"customer": r.name, "name": r.customer_name, "contact": r.mobile_no, "client_id": clients.get(r.name)}
        for r in rows[:limit]
    ]


def on_customer_update(doc, method=None) -> None:
    """doc_events: Customer on_update. Its clients follow its name, phone and email."""
    if doc.flags.from_rxlabel:
        return
    values = {"client_name": doc.customer_name}
    if doc.mobile_no:
        values["contact"] = doc.mobile_no
    if doc.email_id:
        values["email"] = doc.email_id
    for name in frappe.get_all(CLIENT, filters={"customer": doc.name}, pluck="name"):
        have = frappe.db.get_value(CLIENT, name, list(values), as_dict=True)
        if any((have.get(k) or "") != (v or "") for k, v in values.items()):
            frappe.db.set_value(CLIENT, name, values, update_modified=False)


def on_contact_update(doc, method=None) -> None:
    """doc_events: Contact on_update. A Customer's primary contact changed in ERPNext:
    its clients follow the phone and email."""
    if doc.flags.from_rxlabel or not doc.is_primary_contact:
        return
    for link in doc.links:
        if link.link_doctype != "Customer":
            continue
        values = {k: v for k, v in (("contact", doc.mobile_no or doc.phone), ("email", doc.email_id)) if v}
        if values:
            for name in frappe.get_all(CLIENT, filters={"customer": link.link_name}, pluck="name"):
                frappe.db.set_value(CLIENT, name, values, update_modified=False)


def link_existing() -> int:
    """Clients without a Customer get one (found or made). Returns how many were linked."""
    if not frappe.db.has_column(CLIENT, "customer"):
        return 0
    done = 0
    for c in frappe.get_all(CLIENT, filters={"customer": ["is", "not set"]},
                            fields=["name", "client_name", "contact", "email"], order_by="name asc"):
        try:
            customer = ensure(c.client_name, c.contact, c.email)
        except Exception:  # noqa: BLE001 - one bad row mustn't stop the rest; it links at its next edit
            frappe.log_error(title=f"RxLabel: couldn't link client {c.name} to a Customer")
            continue
        if customer:
            frappe.db.set_value(CLIENT, c.name, "customer", customer, update_modified=False)
            done += 1
    return done


def labels_for(customer: str) -> list[dict]:
    """A person's saved labels at every branch (for other apps, e.g. Rx Care)."""
    clients = frappe.get_all(CLIENT, filters={"customer": customer}, fields=["name", "branch"])
    if not clients:
        return []
    branch = {str(c.name): c.branch for c in clients}
    return [
        {"branch": branch.get(str(r.client)), "product": r.product, "instructions": r.instructions,
         "warning": r.warning}
        for r in frappe.get_all(CLIENT_LABEL, filters={"client": ["in", list(branch)]},
                                fields=["client", "product", "instructions", "warning"], order_by="name asc")
    ]
