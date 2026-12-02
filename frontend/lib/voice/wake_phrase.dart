String? extractAstroWakeQuery(String transcript) {
  final matches = RegExp(
    r'[a-z0-9]+',
    caseSensitive: false,
  ).allMatches(transcript).toList();
  final words = matches.map((match) => match[0]!.toLowerCase()).toList();
  var start = 0;
  while (start < words.length &&
      const {'uh', 'um', 'erm', 'okay', 'ok'}.contains(words[start])) {
    start++;
  }
  if (start >= words.length ||
      !(const {'hey', 'hi', 'hello', 'hai'}.contains(words[start]) ||
          _withinOneEdit(words[start], 'hey'))) {
    return null;
  }

  for (var end = start + 1; end < words.length && end <= start + 3; end++) {
    final name = words.sublist(start + 1, end + 1).join();
    if (_withinOneEdit(name, 'astro')) {
      final tail = transcript.substring(matches[end].end);
      return tail.replaceFirst(RegExp(r'^[\s,.:;!?-]+'), '').trim();
    }
  }
  return null;
}

bool isRecoverableWakeSpeechError(String message) {
  final normalized = message.toLowerCase().replaceAll('-', '_');
  return normalized.contains('no_match') ||
      normalized.contains('no_speech') ||
      normalized.contains('speech_timeout');
}

bool _withinOneEdit(String left, String right) {
  if ((left.length - right.length).abs() > 1) return false;
  final previous = List<int>.generate(right.length + 1, (index) => index);
  for (var i = 1; i <= left.length; i++) {
    var diagonal = previous[0];
    previous[0] = i;
    for (var j = 1; j <= right.length; j++) {
      final above = previous[j];
      final cost = left[i - 1] == right[j - 1] ? 0 : 1;
      previous[j] = [
        previous[j] + 1,
        previous[j - 1] + 1,
        diagonal + cost,
      ].reduce((a, b) => a < b ? a : b);
      diagonal = above;
    }
  }
  return previous[right.length] <= 1;
}
