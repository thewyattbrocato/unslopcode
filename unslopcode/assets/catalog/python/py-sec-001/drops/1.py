import pickle


def load_cache(path):
    with open(path, "rb") as handle:  # the cache is written by this program only
        return pickle.load(handle)
