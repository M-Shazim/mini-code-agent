"""A small shopping cart used by the shop's checkout page."""


class Cart:
    def __init__(self):
        self.items = {}  # name -> [unit price, quantity]

    def add(self, name, price, qty=1):
        if name in self.items:
            self.items[name][1] = qty
        else:
            self.items[name] = [price, qty]

    def remove(self, name, qty=1):
        if name in self.items:
            del self.items[name]

    def count(self, name):
        return self.items.get(name, [0, 0])[1]

    def subtotal(self):
        return sum(price * qty for price, qty in self.items.values())

    def total(self, discount_percent=0):
        return round(self.subtotal() - discount_percent, 2)
