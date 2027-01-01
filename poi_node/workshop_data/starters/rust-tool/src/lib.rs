//! Counts words in a stream. It keeps one line and the distinct words in memory, never the whole file.
use std::collections::HashMap;
use std::io::{self, BufRead};

/// How often each word occurs. Words are letters and digits, in small letters.
pub fn count(mut input: impl BufRead) -> io::Result<HashMap<String, u64>> {
    let (mut counts, mut line) = (HashMap::new(), Vec::new());
    loop {
        line.clear();
        if input.read_until(b'\n', &mut line)? == 0 {
            return Ok(counts);
        }
        // A wrong byte costs one word, not the whole file.
        for word in String::from_utf8_lossy(&line).split(|letter: char| !letter.is_alphanumeric()).filter(|word| !word.is_empty()) {
            *counts.entry(word.to_lowercase()).or_insert(0) += 1;
        }
    }
}

/// The `most` commonest words. Words with the same count stand in alphabetical order, so the result is always the same.
pub fn commonest(counts: HashMap<String, u64>, most: usize) -> Vec<(String, u64)> {
    let mut all: Vec<_> = counts.into_iter().collect();
    all.sort_unstable_by(|left, right| right.1.cmp(&left.1).then_with(|| left.0.cmp(&right.0)));
    all.truncate(most);
    all
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn counts_without_regard_to_capitals_and_marks() {
        let counts = count("Tea, tea! Über über\n2 cups".as_bytes()).unwrap();
        assert_eq!((counts["tea"], counts["über"], counts["2"], counts.len()), (2, 2, 1, 4));
    }

    #[test]
    fn survives_wrong_bytes_and_empty_input() {
        assert_eq!(count(&b"tea \xff\xfe tea"[..]).unwrap()["tea"], 2);
        assert!(count(&b""[..]).unwrap().is_empty());
    }

    #[test]
    fn orders_ties_by_name() {
        let found = commonest(count("b a c c".as_bytes()).unwrap(), 2);
        assert_eq!(found, [("c".to_string(), 2), ("a".to_string(), 1)]);
    }
}
