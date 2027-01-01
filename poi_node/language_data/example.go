package main

import (
	"fmt"
	"strings"
)

// countWords counts each word, ignoring case.
func countWords(text string) map[string]int {
	counts := make(map[string]int)
	for _, word := range strings.Fields(strings.ToLower(text)) {
		counts[word]++
	}
	return counts
}

func main() {
	fmt.Println(countWords("to be or not to be")["be"])
}
