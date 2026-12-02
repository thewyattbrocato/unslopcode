def pair(names, values, rows):
    combined = list(zip(names, values, strict=True))
    prefix = list(zip(names, values, strict=False))
    single = list(zip(names))
    columns = list(zip(*rows, strict=True))
    return combined, prefix, single, columns
