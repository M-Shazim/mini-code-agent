The workspace has a small shopping cart, `shop.py`, with a test file. Customers reported these problems:

1. "I added 2 apples, then 3 more apples, and the cart says 3 apples."
2. "I removed one apple and all my apples were gone."
3. "With a 10% discount my 50.00 order cost 40.00, it should be 45.00."

Fix the bugs. Keep the public API of `Cart` the same (method names and arguments). Removing more than you
have, or something not in the cart, must not raise; the item just disappears or nothing happens. `total()`
rounds to 2 decimals. Add tests that would have caught each reported bug.
