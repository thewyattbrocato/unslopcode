def pair(names, values, rows):
    combined = list(zip(names, values))  # hit
    mapping = dict(zip(names, values))  # hit
    columns = list(zip(*rows))  # hit
    return combined, mapping, columns
