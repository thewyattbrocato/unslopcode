ZONES = {"US": "domestic", "CA": "near", "MX": "near"}
SIZES = ((30, "freight"), (5, "parcel"))


def zone(country):
    return ZONES.get(country, "far")


def size(weight):
    return next((name for limit, name in SIZES if weight > limit), "letter")


def speed(order):
    if order.express:
        return "express"
    return "priority" if order.priority else "ground"


def shipping_label(order):
    if order.cancelled:
        return None
    label = f"{zone(order.country)}-{size(order.weight)}-{speed(order)}"
    if any(item.hazardous for item in order.items):
        return label + "-hazmat"
    return label
