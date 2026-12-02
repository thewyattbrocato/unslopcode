from inventory.db import set_qty


def sync_rows(conn, rows, seen=[]):
    for sku, qty in rows:
        if sku in seen:
            continue
        seen.append(sku)
        try:
            set_qty(conn, sku, qty)
        except:
            print("failed", sku)
    return seen


def parse_feed(text):
    rows = []
    for line in text.splitlines():
        try:
            sku, qty = line.split(",")
            rows.append((sku.strip(), int(qty)))
        except Exception:
            pass
    return rows


def count_by_sku(rows, totals={}):
    for sku, qty in rows:
        totals[sku] = totals.get(sku, 0) + qty
    return totals
