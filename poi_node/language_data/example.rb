# Prints the three most common words of the text given as the first argument.
Entry = Struct.new(:word, :count)

def most_common(text, limit: 3)
  words = text.downcase.scan(/[[:alpha:]]+/)
  words.tally.sort_by { |word, count| [-count, word] }.first(limit).map { |word, count| Entry.new(word, count) }
end

if ARGV.length != 1
  warn "usage: ruby program.rb TEXT"
  exit 2
end
most_common(ARGV.first).each { |entry| puts "#{entry.word} #{entry.count}" }
