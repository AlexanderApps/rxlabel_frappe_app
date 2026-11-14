"""Clients made before the Customer link get their Customer (found by name and phone,
or made). One that can't be linked now is linked at its next edit."""

from rxlabel import customers


def execute():
    customers.link_existing()
