use pyo3::prelude::*;

const FILLERS: &[&str] = &["uh", "um", "erm", "er", "ehm", "hmm"];
const PUNCTUATION: &[char] = &[
	'.', ',', '?', '!', ':', ';', '"', '\'', '(', ')', '[', ']', '{', '}',
];

fn normalize_text(text: &str, fillers: &[String]) -> String {
	let mut cleaned = Vec::new();
	let mut previous_word = String::new();

	for token in text.split_whitespace() {
		let word = token
			.trim_matches(|character| PUNCTUATION.contains(&character))
			.to_lowercase();

		if FILLERS.contains(&word.as_str()) || fillers.iter().any(|filler| filler == &word) {
			continue;
		}
		if !word.is_empty()
			&& word == previous_word
			&& !matches!(word.as_str(), "no" | "not" | "yes")
		{
			continue;
		}

		cleaned.push(token);
		if !word.is_empty() {
			previous_word = word;
		}
	}

	cleaned.join(" ")
}

#[pyfunction]
#[pyo3(signature = (text, language, fillers=None))]
fn normalize(text: &str, language: &str, fillers: Option<Vec<String>>) -> String {
	let _ = language;
	normalize_text(text, fillers.as_deref().unwrap_or_default())
}

#[pymodule]
fn astro_speech(module: &Bound<'_, PyModule>) -> PyResult<()> {
	module.add_function(wrap_pyfunction!(normalize, module)?)?;
	Ok(())
}

#[cfg(test)]
mod tests {
	use super::normalize_text;

	#[test]
	fn removes_fillers_and_adjacent_repetitions() {
		assert_eq!(normalize_text("Um, I I do not not know.", &[]), "I do not not know.");
	}

	#[test]
	fn preserves_non_adjacent_repetitions() {
		assert_eq!(normalize_text("yes, I know, yes", &[]), "yes, I know, yes");
	}

	#[test]
	fn removes_configured_language_fillers() {
		let fillers = vec!["regionalfiller".to_string()];
		assert_eq!(
			normalize_text("regionalfiller answer", &fillers),
			"answer"
		);
	}
}
