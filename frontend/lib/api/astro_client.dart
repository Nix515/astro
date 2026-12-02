import 'dart:convert';
import 'dart:math';

import 'package:crypto/crypto.dart';
import 'package:http/http.dart' as http;

class AstroApiClient {
  AstroApiClient({
    required String endpoint,
    required this.deviceId,
    required this.secret,
  }) : endpoint = endpoint.replaceFirst(RegExp(r'/+$'), '');

  final String endpoint;
  final String deviceId;
  final String secret;
  final Random _random = Random.secure();

  Future<Map<String, dynamic>> provisionDevice(
    String accessToken, {
    required bool web,
  }) async {
    final response = await http
        .post(
          Uri.parse('$endpoint/v1/auth/provision'),
          headers: {
            'Content-Type': 'application/json',
            'Authorization': 'Bearer $accessToken',
          },
          body: jsonEncode({'platform': web ? 'web' : 'native'}),
        )
        .timeout(const Duration(seconds: 12));
    final decoded = jsonDecode(utf8.decode(response.bodyBytes));
    if (response.statusCode < 200 || response.statusCode >= 300) {
      throw AstroApiException(
        decoded is Map && decoded['detail'] != null
            ? decoded['detail'].toString()
            : 'Sign-in provisioning failed (${response.statusCode}).',
      );
    }
    if (decoded is! Map<String, dynamic>) {
      throw const AstroApiException(
        'Provisioning returned an unexpected response.',
      );
    }
    return decoded;
  }

  Future<void> revokeDevice(String accessToken) async {
    final response = await http
        .post(
          Uri.parse('$endpoint/v1/auth/revoke'),
          headers: {'Authorization': 'Bearer $accessToken'},
        )
        .timeout(const Duration(seconds: 12));
    if (response.statusCode < 200 || response.statusCode >= 300) {
      throw const AstroApiException('Could not revoke device credentials.');
    }
  }

  Future<void> health() async {
    final response = await http
        .get(Uri.parse('$endpoint/health'))
        .timeout(const Duration(seconds: 8));
    if (response.statusCode != 200) {
      throw AstroApiException(
        'Backend health check returned ${response.statusCode}.',
      );
    }
  }

  Future<Map<String, dynamic>> voiceQuery({
    required String text,
    required String language,
  }) => _signedPost('/v1/voice/query', {'text': text, 'language': language});

  Future<Map<String, dynamic>> chat({
    required String text,
    required String language,
    required String sessionId,
    String responseStyle = 'balanced',
  }) => _signedPost('/v1/chat', {
    'text': text,
    'language': language,
    'session_id': sessionId,
    'response_style': responseStyle,
  }, timeout: const Duration(seconds: 50));

  Future<void> clearChat(String sessionId) async {
    if (deviceId.isEmpty || secret.length < 32) {
      throw const AstroApiException('Valid device credentials are required.');
    }
    final timestamp = DateTime.now().millisecondsSinceEpoch ~/ 1000;
    final nonce = List.generate(
      32,
      (_) => _nonceAlphabet[_random.nextInt(_nonceAlphabet.length)],
    ).join();
    final path = '/v1/chat/${Uri.encodeComponent(sessionId)}';
    final canonical = '$timestamp.$nonce.DELETE.$path.';
    final signature = Hmac(
      sha256,
      utf8.encode(secret),
    ).convert(utf8.encode(canonical)).toString();
    final response = await http
        .delete(
          Uri.parse('$endpoint$path'),
          headers: {
            'X-Astro-Device': deviceId,
            'X-Astro-Timestamp': '$timestamp',
            'X-Astro-Nonce': nonce,
            'X-Astro-Signature': signature,
          },
        )
        .timeout(const Duration(seconds: 12));
    if (response.statusCode < 200 || response.statusCode >= 300) {
      throw const AstroApiException('Could not clear the chat.');
    }
  }

  Future<Map<String, dynamic>> chatHistory(String sessionId) async {
    if (deviceId.isEmpty || secret.length < 32) {
      throw const AstroApiException('Valid device credentials are required.');
    }
    final timestamp = DateTime.now().millisecondsSinceEpoch ~/ 1000;
    final nonce = List.generate(
      32,
      (_) => _nonceAlphabet[_random.nextInt(_nonceAlphabet.length)],
    ).join();
    final path = '/v1/chat/${Uri.encodeComponent(sessionId)}';
    final canonical = '$timestamp.$nonce.GET.$path.';
    final signature = Hmac(
      sha256,
      utf8.encode(secret),
    ).convert(utf8.encode(canonical)).toString();
    final response = await http
        .get(
          Uri.parse('$endpoint$path'),
          headers: {
            'X-Astro-Device': deviceId,
            'X-Astro-Timestamp': '$timestamp',
            'X-Astro-Nonce': nonce,
            'X-Astro-Signature': signature,
          },
        )
        .timeout(const Duration(seconds: 12));
    final decoded = jsonDecode(utf8.decode(response.bodyBytes));
    if (response.statusCode < 200 || response.statusCode >= 300) {
      throw AstroApiException(
        decoded is Map && decoded['detail'] != null
            ? decoded['detail'].toString()
            : 'Could not load chat history.',
      );
    }
    if (decoded is! Map<String, dynamic>) {
      throw const AstroApiException('Could not load chat history.');
    }
    return decoded;
  }

  Future<Map<String, dynamic>> deviceCommand({
    required String target,
    required String action,
    required Map<String, dynamic> parameters,
  }) => _signedPost('/v1/devices/command', {
    'target': target,
    'action': action,
    'parameters': parameters,
  });

  Future<Map<String, dynamic>> _signedPost(
    String path,
    Map<String, dynamic> payload, {
    Duration timeout = const Duration(seconds: 12),
  }) async {
    if (deviceId.isEmpty || secret.length < 32) {
      throw const AstroApiException('Valid device credentials are required.');
    }

    final timestamp = DateTime.now().millisecondsSinceEpoch ~/ 1000;
    final nonce = List.generate(
      32,
      (_) => _nonceAlphabet[_random.nextInt(_nonceAlphabet.length)],
    ).join();
    final body = jsonEncode(payload);
    final canonical = '$timestamp.$nonce.POST.$path.$body';
    final signature = Hmac(
      sha256,
      utf8.encode(secret),
    ).convert(utf8.encode(canonical)).toString();

    final response = await http
        .post(
          Uri.parse('$endpoint$path'),
          headers: {
            'Content-Type': 'application/json',
            'X-Astro-Device': deviceId,
            'X-Astro-Timestamp': '$timestamp',
            'X-Astro-Nonce': nonce,
            'X-Astro-Signature': signature,
          },
          body: body,
        )
        .timeout(timeout);

    final dynamic decoded;
    try {
      decoded = jsonDecode(utf8.decode(response.bodyBytes));
    } on FormatException {
      throw AstroApiException(
        'Astro returned an unreadable response (${response.statusCode}).',
      );
    }
    if (response.statusCode < 200 || response.statusCode >= 300) {
      final detail = decoded is Map<String, dynamic> ? decoded['detail'] : null;
      throw AstroApiException(
        detail?.toString() ?? 'Request failed (${response.statusCode}).',
      );
    }
    if (decoded is! Map<String, dynamic>) {
      throw const AstroApiException('Astro returned an unexpected response.');
    }
    return decoded;
  }

  static const _nonceAlphabet =
      'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-';
}

class AstroApiException implements Exception {
  const AstroApiException(this.message);

  final String message;

  @override
  String toString() => message;
}
