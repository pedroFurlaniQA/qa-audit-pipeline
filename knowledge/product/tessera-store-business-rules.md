# Tessera Store: business rules

Product documentation written by the team, for the agents that design tests and analyse failures.
Put here what a new tester would need to be told: the rules behind the screens, the exact
wording the product uses, and what is deliberately out of scope. One topic per heading.

## Free shipping threshold

Orders with a subtotal of 100.00 or more ship free. Below 100.00 the customer pays a flat rate of 9.90, whatever the size of the order. The threshold is inclusive: an order of exactly 100.00 ships free. The shipping page shows the result as "Shipping: free" or "Shipping: $9.90", with a colon after the word Shipping.

## Login and failed attempts

A registered user logs in with a username and a password and lands on the account page. A wrong password keeps the user on the login page and shows the same message whether the username exists or not, "Invalid username or password", so that the page never reveals which usernames are registered. There is no lockout after repeated failures yet; do not write scenarios that expect one.

## Customer registration and the welcome email

A customer is registered with a full name, an email and a phone, all three required, through the registration page or through POST /api/customers. The email must be unique: a second registration with the same email is refused with status 409. Every successful registration stores one row in the customers table and queues exactly one welcome message in email_outbox for the same address. A refused registration stores nothing and queues nothing.

## Cart counter wording

The products page shows the number of items in the cart as "Cart: 1 item" for one item and "Cart: 2 items" for more, with a colon and with the plural only above one.
