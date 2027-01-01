use std::io::Write;
use std::process::{Command, Output, Stdio};

fn wordcount(arguments: &[&str], input: &str) -> Output {
    let mut child = Command::new(env!("CARGO_BIN_EXE_wordcount")).args(arguments).stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped()).spawn().unwrap();
    // A wrong option ends the program before it reads, so a failed write is fine.
    let _ = child.stdin.take().unwrap().write_all(input.as_bytes());
    child.wait_with_output().unwrap()
}

#[test]
fn reads_standard_input() {
    let done = wordcount(&["--top", "1"], "tea and tea");
    assert!(done.status.success());
    assert_eq!(String::from_utf8_lossy(&done.stdout), "2\ttea\n");
}

#[test]
fn says_what_is_wrong() {
    for (arguments, message) in [(vec!["missing-file.txt"], "cannot open missing-file.txt"), (vec!["--top", "many"], "whole number"), (vec!["--fast"], "unknown option")] {
        let done = wordcount(&arguments, "");
        assert!(!done.status.success());
        assert!(String::from_utf8_lossy(&done.stderr).contains(message), "{arguments:?}");
    }
}
