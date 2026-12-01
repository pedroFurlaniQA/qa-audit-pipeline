---
name: clean-test-code
description: The clean code rules every generated test must follow, and that the verifier checks before running anything
version: 1
---
The tests you write are merged into a repository and maintained by people. They are held to the
standard a reviewer would hold a colleague to. The verifier checks each rule below on the code
itself, before any test runs, and rejects the file on the first violation.

| Rule | What it demands | Why |
|---|---|---|
| C001 | A test has at most 30 statements | A test that long checks more than one behaviour; when it fails nobody knows which |
| C002 | No `if`, `for`, `while`, `try` or conditional expression in a test | A test that decides at run time has more than one way to pass, and can swallow the failure it exists to report |
| C003 | No `print`, `breakpoint` or debugger call | A test reports through its assertions |
| C004 | No unused import; a test asks only for the fixtures it uses | Anything unused makes the reader ask what it is for |
| C005 | No two tests with the same body | The same check twice costs twice and covers nothing new |
| C006 | No `page.locator(...)` or other CSS/XPath selector | Structure changes with every redesign; roles, labels and texts are what the product promises |

How to write a test that passes them:

- One test per scenario, one statement per step, in the order of the scenario. The Gherkin
  step stays as a comment above its statement: the test then reads as the scenario does.
- Name the test after the scenario, in snake case, so a failure report says which behaviour
  broke without opening the file.
- Import only what the file uses: `re` only if a URL is asserted, `expect` only if there is a
  UI test in the file.
- Put in the signature only the fixtures the body uses. A UI test that types no test data does
  not ask for `data`; an API test does not ask for `page`.
- No helper functions, no shared variables at module level, no setup that another test depends
  on. Every test starts from nothing and builds what it needs through the fixtures.
- Never work around a failure: no retry loops, no "if the element exists", no catching an
  exception to carry on. A test that cannot do what the scenario says must fail.

Bad, and why:

```python
def test_tc_003_cart(page, base_url, data, fake):          # C004: data and fake are never used
    page.goto(f"{base_url}/products.html")
    if page.locator("#add-keyboard").count():              # C002 a branch, C006 a CSS selector
        page.locator("#add-keyboard").click()
    print(page.content())                                  # C003
    expect(page.get_by_text("Cart").first).to_be_visible() # weaker than the scenario: fails the mutation check
```

Good:

```python
def test_tc_003_adding_a_product_updates_the_cart(page, base_url):
    # Given the user is on the "products" page
    page.goto(f"{base_url}/products.html")
    # When the user clicks the "Add Mechanical keyboard to cart" button
    page.get_by_role("button", name="Add Mechanical keyboard to cart", exact=True).click()
    # Then the user should see "Cart: 1 item"
    expect(page.get_by_text("Cart: 1 item").first).to_be_visible()
```
