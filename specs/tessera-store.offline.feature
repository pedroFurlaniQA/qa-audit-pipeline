Feature: Tessera Store

  @TC-001 @REQ-001 @AC-001-1
  Scenario: Registered user logs in with valid credentials
    Given I am on the "login" page
    When I type "{{standard_username}}" into the "Username" field
    And I type "{{standard_password}}" into the "Password" field
    And I click the "Log in" button
    Then the URL should contain "account.html"
    And I should see "You are logged in"

  @TC-002 @REQ-001 @AC-001-2
  Scenario: Login is rejected for a wrong password
    Given I am on the "login" page
    When I type "{{standard_username}}" into the "Username" field
    And I type "not-the-password" into the "Password" field
    And I click the "Log in" button
    Then I should see "Invalid username or password"
    And the URL should contain "login.html"

  @TC-003 @REQ-002 @AC-002-1
  Scenario: Adding a product updates the cart
    Given I am on the "products" page
    When I click the "Add Mechanical keyboard to cart" button
    Then I should see "Cart: 1 item"

  @TC-004 @REQ-003 @AC-003-1
  Scenario: An order just below the threshold pays flat shipping
    Given I am on the "shipping" page
    When I type "99.99" into the "Order subtotal" field
    And I click the "Calculate shipping" button
    Then I should see "Shipping: $9.90"

  @TC-005 @REQ-003 @AC-003-2
  Scenario: An order of exactly the threshold ships free
    Given I am on the "shipping" page
    When I type "100.00" into the "Order subtotal" field
    And I click the "Calculate shipping" button
    Then I should see "Shipping: free"

  @TC-006 @REQ-004 @AC-004-1
  Scenario: A visitor creates a customer account
    Given I am on the "register" page
    When I type "{{fake.customer_name}}" into the "Full name" field
    And I type "{{fake.customer_email}}" into the "Email" field
    And I type "{{fake.customer_phone}}" into the "Phone" field
    And I click the "Create account" button
    Then I should see "Account created for {{fake.customer_name}}"
