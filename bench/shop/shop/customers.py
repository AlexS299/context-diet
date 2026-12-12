"""Customers and their membership tier. The tier sets the discount on their orders."""
from dataclasses import dataclass
from decimal import Decimal

TIER_DISCOUNTS = {"standard": Decimal("0"), "silver": Decimal("0.05"), "gold": Decimal("0.10")}


@dataclass
class Customer:
    """A shopper. Their tier decides the discount rate on every order."""

    customer_id: str
    name: str
    tier: str = "standard"

    def discount_rate(self):
        """The discount for this customer's tier, e.g. Decimal("0.10") for gold."""
        return TIER_DISCOUNTS[self.tier]


class CustomerRegistry:
    """Every known customer, by customer id."""

    def __init__(self):
        self._customers = {}

    def add(self, customer):
        """Register a customer. Ids must be unique."""
        if customer.customer_id in self._customers:
            raise ValueError(f"duplicate customer id {customer.customer_id!r}")
        self._customers[customer.customer_id] = customer

    def get(self, customer_id):
        """The customer with this id. Raises KeyError when there is none."""
        return self._customers[customer_id]
