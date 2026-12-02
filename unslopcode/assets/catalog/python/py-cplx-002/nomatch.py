FIELDS = (
    "name", "email", "phone", "street", "city", "region", "postcode", "country",
    "company", "title", "manager", "team", "start", "end", "status", "plan",
    "seats", "renewal", "currency", "balance", "credit", "notes", "owner",
    "source", "segment",
)


def contact_card(record):
    return "\n".join(f"{field}: {record.get(field, '')}" for field in FIELDS)
