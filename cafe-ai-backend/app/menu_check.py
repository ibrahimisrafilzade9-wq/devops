"""Sifariş məhsullarını bazadakı menyu ilə tutuşdurma (xarici asılılığı yoxdur, test edilə bilir)."""
import re

SIZE_ALIASES = {
    "kiçik": "s", "kicik": "s", "small": "s", "orta": "m", "medium": "m",
    "yarım": "0.5", "yarim": "0.5", "yarım porsiya": "0.5", "tam": "1 portion", "tam porsiya": "1 portion",
}


def normalize(text: str) -> str:
    text = (text or "").replace("İ", "i").lower()
    text = re.sub(r"\s+", " ", text)
    return text.strip(" .,!?:;\"'")


def get_variants(row: dict) -> dict[str, float]:
    v = row.get("variants")
    if not isinstance(v, dict):
        return {}
    out = {}
    for k, price in v.items():
        try:
            out[str(k)] = float(price)
        except (TypeError, ValueError):
            continue
    return out


def format_price(row: dict) -> str:
    variants = get_variants(row)
    if variants:
        return " / ".join(f"{k}: {p:.2f}" for k, p in variants.items()) + " AZN"
    price = float(row.get("price") or 0)
    return f"{price:.2f} AZN" if price > 0 else "qiymət dəqiqləşdirilməlidir"


def _pick_variant(variants: dict[str, float], size) -> tuple[str, float] | None:
    if not size:
        return None
    s = normalize(str(size))
    s = SIZE_ALIASES.get(s, s)
    for key, price in variants.items():
        if normalize(key) == s:
            return key, price
    hits = [(k, p) for k, p in variants.items() if s and s in normalize(k)]
    return hits[0] if len(hits) == 1 else None


def match_order_items(items: list, menu_rows: list[dict]) -> tuple[list[dict], list[str]]:
    """
    Modelin göndərdiyi məhsulları menyu ilə tutuşdurur.

    Qaytarır:
      matched  -> [{"name", "size", "quantity", "price", "line_total"}]
      problems -> menyuda tapılmayan, birmənalı olmayan, ölçüsü seçilməyən və ya stokda olmayan məhsullar
    """
    menu = {}
    for row in menu_rows:
        key = normalize(row.get("item_name", ""))
        if key:
            menu[key] = row

    matched: list[dict] = []
    problems: list[str] = []

    if not isinstance(items, list) or not items:
        return [], ["sifarişdə məhsul yoxdur"]

    for it in items:
        if not isinstance(it, dict) or not it.get("name"):
            continue
        raw_name = str(it["name"]).strip()
        try:
            q = it.get("quantity")
            qty = 1 if q is None or q == "" else int(q)
        except (TypeError, ValueError):
            qty = 1
        if qty < 1 or qty > 50:
            problems.append(f"{raw_name}: say düzgün deyil ({qty})")
            continue

        norm = normalize(raw_name)
        row = menu.get(norm)
        if row is None:
            # qismən uyğunluq: "2x Matcha Latte" -> "matcha latte", ən uzun uyğunluq qalib gəlir
            # 1) menyu adı müştəri mətninin içindədirsə ("2x Latte") -> ən uzun ad qalib gəlir
            contained = [k for k in menu if k in norm]
            longest = max((len(k) for k in contained), default=0)
            best = [k for k in contained if len(k) == longest]
            # 2) müştəri adın bir hissəsini yazıbsa ("mocha") -> yalnız tək uyğunluq qəbul olunur
            if not best:
                best = [k for k in menu if norm and norm in k]
            if len(best) == 1:
                row = menu[best[0]]
            elif len(best) > 1:
                problems.append(f"{raw_name}: dəqiq hansı məhsul olduğu bilinmir ({', '.join(menu[k]['item_name'] for k in best)})")
                continue
            else:
                problems.append(f"{raw_name}: menyuda yoxdur")
                continue

        if not row.get("is_available", True):
            problems.append(f"{row['item_name']}: hal-hazırda stokda yoxdur")
            continue

        variants = get_variants(row)
        size = None
        if variants:
            picked = _pick_variant(variants, it.get("size"))
            if picked:
                size, price = picked
            elif not it.get("size") and len(variants) == 1:
                size, price = next(iter(variants.items()))
            else:
                options = ", ".join(f"{k}: {p:.2f} AZN" for k, p in variants.items())
                if it.get("size"):
                    problems.append(f"{row['item_name']}: '{it['size']}' ölçüsü yoxdur (mövcud: {options})")
                else:
                    problems.append(f"{row['item_name']}: ölçü seçilməlidir ({options})")
                continue
        else:
            price = float(row.get("price") or 0)

        if price <= 0:
            problems.append(f"{row['item_name']}: qiyməti menyuda qeyd olunmayıb, admin ilə dəqiqləşdirilməlidir")
            continue

        matched.append({
            "name": row["item_name"],
            "size": size,
            "quantity": qty,
            "price": price,
            "line_total": round(price * qty, 2),
        })

    if not matched and not problems:
        problems.append("sifarişdə məhsul yoxdur")
    return matched, problems


def summarize(matched: list[dict]) -> str:
    return ", ".join(
        f"{m['quantity']}x {m['name']}" + (f" ({m['size']})" if m.get("size") else "") for m in matched
    )


def total(matched: list[dict]) -> float:
    return round(sum(m["line_total"] for m in matched), 2)
