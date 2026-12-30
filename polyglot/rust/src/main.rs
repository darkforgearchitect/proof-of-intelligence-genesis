use sha2::{Digest, Sha256};
use std::env;

fn receipt(namespace: &str, subject: &str, content: &str) -> String {
    let digest = Sha256::digest(content.as_bytes());
    format!("{{\"namespace\":{:?},\"subject\":{:?},\"content_sha256\":\"{:x}\"}}", namespace, subject, digest)
}

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.len() != 4 || args[1..].iter().any(|v| v.is_empty()) {
        eprintln!("usage: poi-receipt NAMESPACE SUBJECT CONTENT");
        std::process::exit(2);
    }
    println!("{}", receipt(&args[1], &args[2], &args[3]));
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn stable_digest() {
        assert!(receipt("n", "s", "abc").contains("ba7816bf8f01cfea414140de5dae2223"));
    }
}
