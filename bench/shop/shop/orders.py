"""Placing orders: price them, take the stock and keep the order history."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from shop import pricing


@dataclass(frozen=True)
class OrderLine:
    """One product on an order, at the unit price it had when the order was placed."""

    sku: str
    quantity: int
    unit_price: Decimal

    @property
    def amount(self):
        """Unit price times quantity, before discount and tax."""
        return self.unit_price * self.quantity


@dataclass(frozen=True)
class Order:
    """A placed order. total is what the customer pays."""

    order_id: int
    customer_id: str
    placed_on: date
    lines: tuple
    subtotal: Decimal
    discount: Decimal
    tax: Decimal
    total: Decimal


class OrderBook:
    """Places orders against a catalog and a customer registry, and keeps every order."""

    def __init__(self, catalog, customers):
        self.catalog = catalog
        self.customers = customers
        self.orders = []

    def place(self, customer_id, items, placed_on):
        """Place an order. items is a list of (sku, quantity) pairs.

        Prices the order with the customer's tier discount and tax, takes the stock and stores the order.
        """
        customer = self.customers.get(customer_id)
        lines = tuple(OrderLine(sku, quantity, self.catalog.get(sku).price) for sku, quantity in items)
        subtotal = sum((line.amount for line in lines), Decimal("0"))
        breakdown = pricing.price_order(subtotal, customer.discount_rate())
        self.catalog.take_stock(items)
        order = Order(len(self.orders) + 1, customer_id, placed_on, lines,
                      breakdown.subtotal, breakdown.discount, breakdown.tax, breakdown.total)
        self.orders.append(order)
        return order
