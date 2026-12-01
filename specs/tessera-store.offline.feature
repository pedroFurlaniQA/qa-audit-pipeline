Feature: Tessera Store

  @TC-001 @REQ-001 @AC-001-1
  Scenario: Registered user logs in with valid credentials
    Given the user is on the "login" page
    When the user types "{{standard_username}}" into the "Username" field
    And the user types "{{standard_password}}" into the "Password" field
    And the user clicks the "Log in" button
    Then the URL should contain "account.html"
    And the user should see "You are logged in"

  @TC-002 @REQ-001 @AC-001-2 @negative
  Scenario: Login is rejected for a wrong password
    Given the user is on the "login" page
    When the user types "{{standard_username}}" into the "Username" field
    And the user types "not-the-password" into the "Password" field
    And the user clicks the "Log in" button
    Then the user should see "Invalid username or password"
    And the URL should contain "login.html"

  @TC-003 @REQ-002 @AC-002-1
  Scenario: Adding a product updates the cart
    Given the user is on the "products" page
    When the user clicks the "Add Mechanical keyboard to cart" button
    Then the user should see "Cart: 1 item"

  @TC-004 @REQ-003 @AC-003-1 @boundary
  Scenario: An order just below the threshold pays flat shipping
    Given the user is on the "shipping" page
    When the user types "99.99" into the "Order subtotal" field
    And the user clicks the "Calculate shipping" button
    Then the user should see "Shipping: $9.90"

  @TC-005 @REQ-003 @AC-003-2 @boundary
  Scenario: An order of exactly the threshold ships free
    Given the user is on the "shipping" page
    When the user types "100.00" into the "Order subtotal" field
    And the user clicks the "Calculate shipping" button
    Then the user should see "Shipping: free"

  @TC-006 @REQ-004 @AC-004-1
  Scenario: A visitor creates a customer account
    Given the user is on the "register" page
    When the user types "{{fake.customer_name}}" into the "Full name" field
    And the user types "{{fake.customer_email}}" into the "Email" field
    And the user types "{{fake.customer_phone}}" into the "Phone" field
    And the user clicks the "Create account" button
    Then the user should see "Account created for {{fake.customer_name}}"

  @TC-007 @REQ-003 @AC-003-3 @boundary
  Scenario: An order just above the threshold ships free
    Given the user is on the "shipping" page
    When the user types "100.01" into the "Order subtotal" field
    And the user clicks the "Calculate shipping" button
    Then the user should see "Shipping: free"

  @TC-008 @REQ-005 @AC-005-1 @api
  Scenario: The API registers a customer
    When the client sets the request field "name" to "{{fake.customer_name}}"
    And the client sets the request field "email" to "{{fake.customer_email}}"
    And the client sets the request field "phone" to "{{fake.customer_phone}}"
    And the client sends a "POST" request to "/api/customers"
    Then the response status should be "201"
    And the response field "name" should be "{{fake.customer_name}}"

  @TC-009 @REQ-005 @AC-005-2 @api @negative
  Scenario: The API rejects a customer without a phone
    When the client sets the request field "name" to "{{fake.customer_name}}"
    And the client sets the request field "email" to "{{fake.customer_email}}"
    And the client sets the request field "phone" to ""
    And the client sends a "POST" request to "/api/customers"
    Then the response status should be "400"
    And the response field "error" should be "Name, a valid email and phone are required"

  @TC-010 @REQ-005 @AC-005-3 @integration
  Scenario: A customer registered through the API is stored and welcomed
    When the client sets the request field "name" to "{{fake.customer_name}}"
    And the client sets the request field "email" to "{{fake.customer_email}}"
    And the client sets the request field "phone" to "{{fake.customer_phone}}"
    And the client sends a "POST" request to "/api/customers"
    Then the response status should be "201"
    And the "customers" table should have "1" rows where "email" is "{{fake.customer_email}}"
    And the "email_outbox" table should have "1" rows where "recipient" is "{{fake.customer_email}}"
