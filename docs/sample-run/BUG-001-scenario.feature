Feature: Tessera Store

  @TC-005 @REQ-003 @AC-003-2 @boundary
  Scenario: An order of exactly the threshold ships free
    Given the user is on the "shipping" page
    When the user types "100.00" into the "Order subtotal" field
    And the user clicks the "Calculate shipping" button
    Then the user should see "Shipping: free"
