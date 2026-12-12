"""Products and stock. Every product is keyed by its SKU (stock keeping unit)."""
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal


@dataclass
class Product:
    """Something we sell. price is per unit, before any discount or tax."""

    sku: str
    name: str
    price: Decimal
    stock: int = 0


class Catalog:
    """The products we sell. Stock goes down when an order takes it."""

    def __init__(self):
        self._products = {}

    def add(self, product):
        """Add a product. A SKU can be added only once."""
        if product.sku in self._products:
            raise ValueError(f"duplicate SKU {product.sku!r}")
        self._products[product.sku] = product

    def get(self, sku):
        """The product with this SKU. Raises KeyError when there is none."""
        return self._products[sku]

    def products(self):
        """Every product, in the order it was added."""
        return list(self._products.values())

    def take_stock(self, items):
        """Take (sku, quantity) pairs from stock: all of them, or none if any is short."""
        need = Counter()
        for sku, quantity in items:
            need[sku] += quantity
        for sku, quantity in need.items():
            if quantity > self.get(sku).stock:
                raise ValueError(f"only {self.get(sku).stock} of {sku!r} in stock")
        for sku, quantity in need.items():
            self.get(sku).stock -= quantity
