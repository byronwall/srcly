"""Work out which lamps to order again."""


def reorder_point(sold_per_day: float, lead_days: int) -> int:
    return round(sold_per_day * lead_days * 1.2)


def restock(shelves: list[dict]) -> list[str]:
    wanted = []
    for shelf in shelves:
        for lamp in shelf["lamps"]:
            if lamp["stock"] < reorder_point(lamp["sold_per_day"], shelf["lead_days"]):
                wanted.append(lamp["sku"])
    return wanted
