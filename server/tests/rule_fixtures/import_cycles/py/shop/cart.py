# Found: this one statement loads the package, pricing.py and tax.py; removing it breaks the cycle.
from shop import pricing, tax


class Cart:
    def total(self) -> int:
        return pricing.PRICE + tax.TAX
