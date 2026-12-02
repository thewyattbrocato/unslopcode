def shipping_label(order):  # hit
    if order.cancelled:
        return None
    if order.country == "US":
        zone = "domestic"
    elif order.country in ("CA", "MX"):
        zone = "near"
    else:
        zone = "far"
    if order.weight > 30:
        size = "freight"
    elif order.weight > 5:
        size = "parcel"
    else:
        size = "letter"
    if order.express:
        speed = "express"
    elif order.priority:
        speed = "priority"
    else:
        speed = "ground"
    for item in order.items:
        if item.hazardous:
            return f"{zone}-{size}-{speed}-hazmat"
    while order.notes:
        if order.notes.pop() == "gift":
            return f"{zone}-{size}-{speed}-gift"
    return f"{zone}-{size}-{speed}"
