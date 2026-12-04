"""The signed-in user, in the shape the frontend knows (get_me)."""

from __future__ import annotations

import frappe
from rxlabel_core.access import ANY
from rxlabel_core.errors import AppError

from .access import rxlabel_role


def current_user() -> dict:
    """The signed-in RxLabel user; UNAUTHORIZED for guests, FORBIDDEN for
    users without an RxLabel role."""
    user = frappe.session.user
    if not user or user == "Guest":
        raise AppError("UNAUTHORIZED", "Please sign in.")
    role = rxlabel_role(user)
    if role is None:
        raise AppError("FORBIDDEN", "Your account has no RxLabel role. Ask your administrator.")
    full_name, email = frappe.db.get_value("User", user, ["full_name", "email"]) or (user, None)
    return {"id": user, "name": display_name(user, full_name), "email": email, "role": role, "position": None}


def display_name(user: str, full_name: str | None = None) -> str:
    """The name shown and printed on labels for a user: their full name, unless another
    app supplies one through the `rxlabel_user_name` hook (a function of the user that
    returns a name, or None to leave it), e.g. rx_setup's Print Username."""
    for path in frappe.get_hooks("rxlabel_user_name"):
        try:
            name = frappe.get_attr(path)(user)
        except Exception:  # noqa: BLE001 -- another app's hook never stops RxLabel
            frappe.log_error(title=f"rxlabel_user_name hook {path} failed")
            continue
        if name:
            return name
    return full_name or user


def require(roles=ANY) -> dict:
    me = current_user()
    if me["role"] not in roles:
        raise AppError("FORBIDDEN", "You don't have permission to do that.")
    return me
