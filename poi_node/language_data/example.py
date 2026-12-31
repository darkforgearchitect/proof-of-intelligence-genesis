from collections import Counter


def count_words(text: str) -> Counter[str]:
    """Count each word, ignoring case."""
    return Counter(text.lower().split())


if __name__ == '__main__':
    print(count_words('to be or not to be')['be'])
