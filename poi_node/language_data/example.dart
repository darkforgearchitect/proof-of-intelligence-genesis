/// Count each word, ignoring case.
Map<String, int> countWords(String text) {
  final counts = <String, int>{};
  for (final word in text.toLowerCase().split(RegExp(r'\s+'))) {
    counts.update(word, (count) => count + 1, ifAbsent: () => 1);
  }
  return counts;
}

void main() => print(countWords('to be or not to be')['be']);
