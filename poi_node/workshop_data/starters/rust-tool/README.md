# wordcount

Prints the commonest words of a file or of standard input. It needs only Rust.

```powershell
cargo run -- README.md
cargo run -- --top 3 README.md
cargo test
cargo build --release
```

The finished program is `target\release\wordcount.exe`. Memory grows with the number of distinct words and the longest line, not with the size of the file.
