String? extractAstroWakeQuery(String transcript) {
  final match = RegExp(
    r'^\s*hey[\s,]+astro\b(?:[\s,:-]+|$)',
    caseSensitive: false,
  ).firstMatch(transcript);
  if (match == null) return null;
  return transcript.substring(match.end).trim();
}
