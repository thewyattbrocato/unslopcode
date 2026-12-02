import os  # hit
from collections import OrderedDict, defaultdict  # hit


def word_counts(words):
    table = defaultdict(int)
    for word in words:
        table[word] += 1
    return table
