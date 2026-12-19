from app.menu_check import match_order_items, summarize, total

MENU = [
    {"item_name": "Matcha Latte", "price": 7.5, "is_available": True},
    {"item_name": "Latte", "price": 5, "is_available": True},
    {"item_name": "Cheesecake", "price": 6, "is_available": False},
    {"item_name": "İsti Şokolad", "price": 5.5, "is_available": True},
]


def test_exact_and_quantity():
    matched, problems = match_order_items([{"name": "matcha latte", "quantity": 2}], MENU)
    assert problems == []
    assert matched[0]["name"] == "Matcha Latte"
    assert total(matched) == 15.0
    assert summarize(matched) == "2x Matcha Latte"


def test_partial_prefers_longest():
    matched, problems = match_order_items([{"name": "2x Matcha Latte"}], MENU)
    assert problems == [] and matched[0]["name"] == "Matcha Latte"


def test_out_of_stock():
    matched, problems = match_order_items([{"name": "Cheesecake"}], MENU)
    assert matched == [] and "stokda yoxdur" in problems[0]


def test_missing_item():
    _, problems = match_order_items([{"name": "Pizza"}], MENU)
    assert "menyuda yoxdur" in problems[0]


def test_azerbaijani_capital_i():
    matched, problems = match_order_items([{"name": "isti şokolad"}], MENU)
    assert problems == [] and matched[0]["name"] == "İsti Şokolad"


def test_bad_quantity_and_empty():
    _, problems = match_order_items([{"name": "Latte", "quantity": 0}], MENU)
    assert problems
    _, problems = match_order_items([], MENU)
    assert problems


SIZED = [
    {"item_name": "Americano", "price": 5.5, "variants": {"S": 5.5, "M": 6.0}, "is_available": True},
    {"item_name": "Iced Americano", "price": 6.6, "variants": {"M": 6.6}, "is_available": True},
    {"item_name": "Black Tea", "price": 3.5, "variants": {"S": 3.5, "M": 4.5, "Böyük/Çaynik": 11.4}, "is_available": True},
    {"item_name": "Classic Waffle", "price": 7.5, "variants": {"0.5 portion": 7.5, "1 portion": 12.9}, "is_available": True},
    {"item_name": "Belgian Special Waffle", "price": 0, "is_available": True},
]


def test_size_required_when_multiple():
    _, problems = match_order_items([{"name": "Americano"}], SIZED)
    assert "ölçü seçilməlidir" in problems[0]


def test_size_price_used():
    matched, problems = match_order_items([{"name": "Americano", "size": "m", "quantity": 2}], SIZED)
    assert problems == [] and total(matched) == 12.0
    assert summarize(matched) == "2x Americano (M)"


def test_single_variant_default_and_aliases():
    matched, _ = match_order_items([{"name": "Iced Americano"}], SIZED)
    assert matched[0]["size"] == "M" and matched[0]["price"] == 6.6
    matched, _ = match_order_items([{"name": "Black Tea", "size": "çaynik"}], SIZED)
    assert matched[0]["price"] == 11.4
    matched, _ = match_order_items([{"name": "Classic Waffle", "size": "tam"}], SIZED)
    assert matched[0]["price"] == 12.9


def test_wrong_size_and_zero_price():
    _, problems = match_order_items([{"name": "Iced Americano", "size": "S"}], SIZED)
    assert "ölçüsü yoxdur" in problems[0]
    _, problems = match_order_items([{"name": "Belgian Special Waffle"}], SIZED)
    assert "qiyməti" in problems[0]


def test_partial_name_ambiguous():
    menu = [{"item_name": n, "price": 8, "is_available": True} for n in ("Black Mocha", "White Mocha", "Cherry Mocha")]
    _, problems = match_order_items([{"name": "mocha"}], menu)
    assert "dəqiq hansı məhsul" in problems[0]
    matched, _ = match_order_items([{"name": "cherry"}], menu)
    assert matched[0]["name"] == "Cherry Mocha"
