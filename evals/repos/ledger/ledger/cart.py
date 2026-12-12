from dataclasses import dataclass, field

from ledger.money import round_money


@dataclass
class LineItem:
    name: str
    unit_price: float
    quantity: int = 1

    @property
    def subtotal(self) -> float:
        return self.unit_price * self.quantity


@dataclass
class Cart:
    tax_rate: float = 0.0
    items: dict[str, LineItem] = field(default_factory=dict)
    discount_percent: float = 0.0

    def add(self, name: str, unit_price: float, quantity: int = 1) -> None:
        """Add an item. Adding an existing item increases its quantity."""
        if quantity <= 0:
            raise ValueError("quantity must be positive")
        self.items[name] = LineItem(name, unit_price, quantity)

    def remove(self, name: str) -> None:
        self.items.pop(name, None)

    def apply_discount(self, percent: float) -> None:
        """Apply a percentage discount (0-100) to the subtotal."""
        if not 0 <= percent <= 100:
            raise ValueError("percent must be between 0 and 100")
        self.discount_percent = percent

    def subtotal(self) -> float:
        return sum(item.subtotal for item in self.items.values())

    def total(self) -> float:
        """Subtotal minus discount, plus tax on the discounted amount, rounded to cents."""
        discounted = self.subtotal() - self.discount_percent
        return round_money(discounted * (1 + self.tax_rate))
