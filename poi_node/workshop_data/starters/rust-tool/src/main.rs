use std::error::Error;
use std::fs::File;
use std::io::{self, BufReader, BufWriter, Write};
use std::process::ExitCode;

const USAGE: &str = "usage: wordcount [--top N] [FILE]\nPrints the commonest words of a file, or of standard input.";

fn run() -> Result<(), Box<dyn Error>> {
    let (mut most, mut file) = (10, None);
    let mut given = std::env::args_os().skip(1);
    while let Some(text) = given.next() {
        match text.to_str() {
            Some("--help") => {
                println!("{USAGE}");
                return Ok(());
            }
            Some("--top") => {
                let number = given.next().ok_or("--top needs a number")?;
                most = number.to_str().and_then(|text| text.parse().ok()).ok_or("--top needs a whole number")?;
            }
            Some(text) if text.starts_with("--") => return Err(format!("unknown option {text}\n{USAGE}").into()),
            _ if file.is_none() => file = Some(text),
            _ => return Err(format!("only one file at a time\n{USAGE}").into()),
        }
    }
    let counts = match &file {
        Some(path) => {
            let opened = File::open(path).map_err(|error| format!("cannot open {}: {error}", path.to_string_lossy()))?;
            wordcount::count(BufReader::new(opened))?
        }
        None => wordcount::count(io::stdin().lock())?,
    };
    let mut out = BufWriter::new(io::stdout().lock());
    for (word, times) in wordcount::commonest(counts, most) {
        writeln!(out, "{times}\t{word}")?;
    }
    out.flush()?;
    Ok(())
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        // The reader closed early, as "more" or "Select-Object -First" do. That is not a mistake.
        Err(error) if error.downcast_ref::<io::Error>().is_some_and(|error| error.kind() == io::ErrorKind::BrokenPipe) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("wordcount: {error}");
            ExitCode::FAILURE
        }
    }
}
