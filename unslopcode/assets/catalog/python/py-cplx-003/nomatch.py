"""Functions at or under 15, with the score worked out by hand in the comment."""


def status_text(code):  # cc=15
    if code == 0:
        return 0
    elif code == 1:
        return 1
    elif code == 2:
        return 2
    elif code == 3:
        return 3
    elif code == 4:
        return 4
    elif code == 5:
        return 5
    elif code == 6:
        return 6
    elif code == 7:
        return 7
    elif code == 8:
        return 8
    elif code == 9:
        return 9
    elif code == 10:
        return 10
    elif code == 11:
        return 11
    elif code == 12:
        return 12
    elif code == 13:
        return 13
    else:
        return -1


def straight_line(a, b, c):  # cc=0
    total = a + b
    total *= c
    label = str(total)
    return label.upper()


def tidy_nesting(rows):  # cc=10
    for row in rows:
        if row:
            for cell in row:
                if cell:
                    return cell
    return None


def guard_clauses(a, b, c, d):  # cc=4
    if not a:
        return None
    if not b:
        return None
    if not c:
        return None
    if not d:
        return None
    return a + b + c + d
