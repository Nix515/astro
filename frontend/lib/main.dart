import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:material_ui/material_ui.dart';
import 'package:flutter_tts/flutter_tts.dart';
import 'package:http/http.dart' as http;
import 'package:speech_to_text/speech_to_text.dart';
import 'package:supabase_flutter/supabase_flutter.dart';

import 'api/astro_client.dart';
import 'voice/wake_phrase.dart';

const _ink = Color(0xFF1E2B27);
const _muted = Color(0xFF68756F);
const _paper = Color(0xFFF0F3EF);
const _line = Color(0xFFDCE3DD);
const _green = Color(0xFFBDEB65);
const _coral = Color(0xFFD76B4F);
const _fieldLabel = TextStyle(
  color: _muted,
  fontSize: 10,
  fontWeight: FontWeight.w800,
);
const _apiUrl = String.fromEnvironment('ASTRO_API_URL');

const _supabaseUrl = String.fromEnvironment('SUPABASE_URL');
const _supabaseAnonKey = String.fromEnvironment('SUPABASE_ANON_KEY');
const _starterPrompts = <String, String>{
  'Explain simply': 'Explain a confusing topic in simple terms.',
  'Plan my day': 'Help me make a practical plan for my day.',
  'Draft an email': 'Help me write a clear, polite email.',
  'Explain code': 'Explain what this code does and suggest improvements.',
};

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  if (_supabaseUrl.isNotEmpty && _supabaseAnonKey.isNotEmpty) {
    await Supabase.initialize(
      url: _supabaseUrl,
      publishableKey: _supabaseAnonKey,
    );
  }
  runApp(const AstroApp());
}

class AstroApp extends StatelessWidget {
  const AstroApp({super.key});

  @override
  Widget build(BuildContext context) => MaterialApp(
    title: 'Astro Control',
    debugShowCheckedModeBanner: false,
    theme: ThemeData(
      useMaterial3: true,
      scaffoldBackgroundColor: _paper,
      colorScheme: ColorScheme.fromSeed(
        seedColor: _ink,
        primary: _ink,
        secondary: _green,
        surface: Colors.white,
        error: _coral,
      ),
      textTheme: const TextTheme(
        headlineSmall: TextStyle(color: _ink, fontWeight: FontWeight.w600),
        titleLarge: TextStyle(color: _ink, fontWeight: FontWeight.w700),
        titleMedium: TextStyle(color: _ink, fontWeight: FontWeight.w700),
        bodyLarge: TextStyle(color: _ink),
        bodyMedium: TextStyle(color: _muted),
        labelLarge: TextStyle(fontWeight: FontWeight.w700),
      ),
      inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: const Color(0xFFF8FAF7),
        contentPadding: const EdgeInsets.symmetric(
          horizontal: 14,
          vertical: 13,
        ),
        border: OutlineInputBorder(
          borderRadius: BorderRadius.circular(6),
          borderSide: const BorderSide(color: _line),
        ),
        enabledBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(6),
          borderSide: const BorderSide(color: _line),
        ),
        focusedBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(6),
          borderSide: const BorderSide(color: _ink, width: 1.5),
        ),
      ),
    ),
    home: const AstroHome(),
  );
}

class AstroHome extends StatefulWidget {
  const AstroHome({super.key});

  @override
  State<AstroHome> createState() => _AstroHomeState();
}

class _AstroHomeState extends State<AstroHome> {
  String _deviceId = '';
  String _secret = '';
  final _query = TextEditingController();
  final _target = TextEditingController();
  final _action = TextEditingController();
  final _parameters = TextEditingController(text: '{}');
  final _speech = SpeechToText();
  final _tts = FlutterTts();

  String _language = 'auto';
  String _responseStyle = 'balanced';
  String? _answer;
  String? _answerSource;
  String? _queryError;
  String? _commandResult;
  String? _commandError;
  bool _queryBusy = false;
  bool _commandBusy = false;
  String? _speechError;
  bool _wakeMode = false;
  bool _wakeArmed = false;
  bool _signedIn = false;
  Future<void>? _deviceProvisioning;
  int _chatOperationVersion = 0;
  final String _sessionId = 'astro-main';
  final List<Map<String, String>> _chatMessages = [];

  String get _effectiveEndpoint {
    if (_apiUrl.isNotEmpty) return _apiUrl.replaceFirst(RegExp(r'/+$'), '');
    if (kIsWeb) return Uri.base.origin;
    return '';
  }

  bool get _authConfigured =>
      _supabaseUrl.isNotEmpty && _supabaseAnonKey.isNotEmpty;

  bool get _hasCredentials =>
      _deviceId.trim().isNotEmpty && _secret.length >= 32;

  AstroApiClient get _client => AstroApiClient(
    endpoint: _effectiveEndpoint,
    deviceId: _deviceId.trim(),
    secret: _secret,
  );

  @override
  void initState() {
    super.initState();
    if (_authConfigured) {
      _signedIn = Supabase.instance.client.auth.currentUser != null;
      Supabase.instance.client.auth.onAuthStateChange.listen((event) {
        if (!mounted) return;
        setState(() {
          _signedIn = event.session?.user != null;
          if (event.session == null) {
            _deviceId = '';
            _secret = '';
            _chatMessages.clear();
            _answer = null;
            _answerSource = null;
          }
        });
        if (event.event == AuthChangeEvent.signedIn) {
          unawaited(_provisionDevice());
        }
      });
      if (_signedIn) _provisionDevice();
    }
  }

  Future<void> _provisionDevice() async {
    if (!_authConfigured || !_signedIn) return;
    final pending = _deviceProvisioning;
    if (pending != null) {
      await pending;
      return;
    }
    final attempt = _requestDeviceCredentials();
    _deviceProvisioning = attempt;
    try {
      await attempt;
    } finally {
      if (identical(_deviceProvisioning, attempt)) {
        _deviceProvisioning = null;
      }
    }
  }

  Future<void> _requestDeviceCredentials() async {
    if (_effectiveEndpoint.isEmpty) {
      if (mounted) {
        setState(
          () => _queryError = 'You are signed in, but this app build has no Astro API URL configured.',
        );
      }
      return;
    }
    final session = Supabase.instance.client.auth.currentSession;
    if (session == null) return;
    try {
      final result = await _client.provisionDevice(
        session.accessToken,
        web: kIsWeb,
      );
      if (!mounted ||
          !_signedIn ||
          Supabase.instance.client.auth.currentSession?.user.id !=
              session.user.id) {
        return;
      }
      setState(() {
        _deviceId = result['device_id'].toString();
        _secret = result['secret'].toString();
      });
      unawaited(_loadChatHistory());
    } on AstroApiException catch (error) {
      if (mounted) setState(() => _queryError = error.message);
    } on TimeoutException {
      if (mounted) {
        setState(
          () => _queryError = 'Astro account setup timed out. Check your connection and try again.',
        );
      }
    } on http.ClientException {
      if (mounted) {
        setState(
          () => _queryError = 'Could not reach Astro account services. Check the API URL and its CORS origin setting.',
        );
      }
    } catch (_) {
      if (mounted) {
        setState(
          () => _queryError = 'Could not reach Astro account services. Check the API URL and its CORS origin setting.',
        );
      }
    }
  }

  @override
  void dispose() {
    _tts.stop();
    _query.dispose();
    _target.dispose();
    _action.dispose();
    _parameters.dispose();
    super.dispose();
  }

  Future<void> _clearChat() async {
    _chatOperationVersion++;
    if (_hasCredentials) {
      try {
        await _client.clearChat(_sessionId);
      } on AstroApiException catch (error) {
        if (mounted) setState(() => _queryError = error.message);
        return;
      }
    }
    if (!mounted) return;
    setState(() {
      _chatMessages.clear();
      _answer = null;
      _answerSource = null;
      _queryError = null;
    });
  }

  Future<void> _loadChatHistory() async {
    if (!_hasCredentials) return;
    final operationVersion = _chatOperationVersion;
    try {
      final result = await _client.chatHistory(_sessionId);
      final messages = result['messages'];
      if (!mounted ||
          operationVersion != _chatOperationVersion ||
          messages is! List) {
        return;
      }
      setState(() {
        _chatMessages
          ..clear()
          ..addAll(
            messages.whereType<Map>().map(
              (message) => {
                'role': message['role']?.toString() ?? 'assistant',
                'text': message['text']?.toString() ?? '',
              },
            ),
          );
        if (_chatMessages.isNotEmpty) {
          final latest = _chatMessages.last;
          _answer = latest['text'];
          _answerSource = 'conversation';
        }
      });
    } on AstroApiException catch (error) {
      if (mounted && operationVersion == _chatOperationVersion && !_queryBusy) {
        setState(() => _queryError = error.message);
      }
    } on TimeoutException {
      if (mounted && operationVersion == _chatOperationVersion && !_queryBusy) {
        setState(
          () => _queryError =
              'Could not load your previous conversation in time.',
        );
      }
    } catch (_) {
      if (mounted && operationVersion == _chatOperationVersion && !_queryBusy) {
        setState(
          () => _queryError = 'Could not load your previous conversation. Check your connection.',
        );
      }
    }
  }

  Future<void> _speakAnswer() async {
    if (_answer == null) return;
    try {
      if (_language != 'auto') {
        const localeIds = {'en': 'en-US', 'lug': 'lg-UG', 'nyn': 'nyn-UG'};
        await _tts.setLanguage(localeIds[_language] ?? _language);
      }
      await _tts.setSpeechRate(0.48);
      await _tts.setPitch(1.05);
      await _tts.speak(_answer!);
    } catch (_) {
      if (mounted) {
        setState(
          () => _speechError = 'Speech playback is unavailable on this device.',
        );
      }
    }
  }

  Future<void> _sendQuery() async {
    if (_queryBusy) return;
    final text = _query.text.trim();
    if (text.isEmpty) {
      setState(() => _queryError = 'Enter or speak a question first.');
      return;
    }
    if (!_signedIn) {
      await _openAuth();
      if (!mounted || !_signedIn) return;
    }
    if (!_hasCredentials) await _provisionDevice();
    if (!mounted || !_hasCredentials) return;
    if (_effectiveEndpoint.isEmpty) {
      setState(
        () => _queryError = 'Configure ASTRO_API_URL for this mobile build.',
      );
      return;
    }
    _chatOperationVersion++;
    setState(() {
      _queryBusy = true;
      _queryError = null;
      _answer = null;
      _answerSource = null;
    });
    try {
      final result = await _client.chat(
        text: text,
        language: _language,
        sessionId: _sessionId,
        responseStyle: _responseStyle,
      );
      if (!mounted) return;
      setState(() {
        final answer = result['answer']?.toString() ?? 'No answer found.';
        _chatMessages
          ..add({'role': 'user', 'text': text})
          ..add({'role': 'assistant', 'text': answer});
        _answer = answer;
        _answerSource = result['source']?.toString();
        _query.clear();
      });
    } on AstroApiException catch (error) {
      if (mounted) setState(() => _queryError = error.message);
    } on TimeoutException {
      if (mounted) {
        setState(
          () => _queryError = 'Astro is taking longer than usual. Check your connection and try again.',
        );
      }
    } catch (_) {
      if (mounted) {
        setState(
          () => _queryError = 'Could not reach Astro. Check the endpoint.',
        );
      }
    } finally {
      if (mounted) setState(() => _queryBusy = false);
    }
  }

  Future<void> _sendCommand() async {
    if (!_signedIn) {
      await _openAuth();
      if (!mounted || !_signedIn) return;
    }
    if (!_hasCredentials) await _provisionDevice();
    if (!mounted) return;
    if (!_hasCredentials) {
      setState(
        () => _commandError = 'Astro could not prepare secure device access. Check the account service status above and try again.',
      );
      return;
    }
    final target = _target.text.trim();
    final action = _action.text.trim().toLowerCase().replaceAll(
      RegExp(r'\s+'),
      '_',
    );
    if (target.isEmpty || action.isEmpty) {
      setState(() => _commandError = 'Target and action are required.');
      return;
    }

    dynamic decoded;
    try {
      decoded = jsonDecode(_parameters.text);
    } on FormatException {
      setState(() => _commandError = 'Parameters must be valid JSON.');
      return;
    }
    if (decoded is! Map<String, dynamic>) {
      setState(() => _commandError = 'Parameters must be a JSON object.');
      return;
    }

    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Confirm device action'),
        content: Text(
          '$action on $target will be sent to the configured controller.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            style: FilledButton.styleFrom(backgroundColor: _coral),
            onPressed: () => Navigator.pop(context, true),
            child: const Text('Send command'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;

    setState(() {
      _commandBusy = true;
      _commandError = null;
      _commandResult = null;
    });
    try {
      final result = await _client.deviceCommand(
        target: target,
        action: action,
        parameters: decoded,
      );
      if (mounted) {
        setState(
          () => _commandResult = JsonEncoder.withIndent('  ').convert(result),
        );
      }
    } on AstroApiException catch (error) {
      if (mounted) setState(() => _commandError = error.message);
    } catch (_) {
      if (mounted) {
        setState(
          () => _commandError = 'Could not reach Astro. Check the endpoint.',
        );
      }
    } finally {
      if (mounted) setState(() => _commandBusy = false);
    }
  }

  Future<void> _listenInto(
    TextEditingController controller, {
    bool submitQuery = false,
    bool wakeMode = false,
  }) async {
    if (!_signedIn) {
      await _openAuth();
      if (!mounted) return;
      if (!_signedIn) return;
    }
    if (_speech.isListening) {
      _wakeMode = false;
      _wakeArmed = false;
      await _speech.stop();
      if (mounted) setState(() {});
      return;
    }
    final continueWakeMode = wakeMode && _wakeMode;
    _wakeMode = wakeMode;
    if (!continueWakeMode) _wakeArmed = false;
    setState(() => _speechError = null);
    bool available;
    try {
      available = await _speech.initialize(
        onError: (error) {
          if (!mounted) return;
          if (wakeMode &&
              _wakeMode &&
              isRecoverableWakeSpeechError(error.errorMsg)) {
            _wakeArmed = false;
            setState(() => _speechError = null);
            unawaited(_restartWakeListening(controller, submitQuery));
            return;
          }
          setState(() {
            _speechError = error.errorMsg;
            _wakeMode = false;
            _wakeArmed = false;
          });
        },
      );
    } catch (_) {
      if (mounted) {
        setState(() {
          _wakeMode = false;
          _wakeArmed = false;
          _speechError = 'Could not start speech recognition. Check microphone permission and try again.';
        });
      }
      return;
    }
    if (!mounted) return;
    if (!available) {
      setState(() {
        _wakeMode = false;
        _wakeArmed = false;
        _speechError =
            'Speech recognition is unavailable in this browser or device.';
      });
      return;
    }

    String? listenLocale;
    if (_language != 'auto') {
      const localeIds = {'en': 'en_US', 'lug': 'lg_UG', 'nyn': 'nyn_UG'};
      final preferredLocale = localeIds[_language] ?? _language;
      try {
        final speechLocales = await _speech.locales();
        final preferredBase = preferredLocale.split('_').first.toLowerCase();
        final matchingLocale = speechLocales
            .where(
              (locale) =>
                  locale.localeId.toLowerCase() ==
                  preferredLocale.toLowerCase(),
            )
            .followedBy(
              speechLocales.where(
                (locale) =>
                    locale.localeId.toLowerCase().startsWith(
                      '$preferredBase-',
                    ) ||
                    locale.localeId.toLowerCase().startsWith(
                      '${preferredBase}_',
                    ),
              ),
            )
            .firstOrNull;
        listenLocale = matchingLocale?.localeId ?? preferredLocale;
      } catch (_) {
        listenLocale = null;
      }
    }

    try {
      await _speech.listen(
        listenOptions: SpeechListenOptions(
          partialResults: true,
          localeId: listenLocale,
          pauseFor: wakeMode
              ? const Duration(milliseconds: 1800)
              : const Duration(milliseconds: 1200),
          listenMode: wakeMode ? ListenMode.confirmation : ListenMode.dictation,
        ),
        onResult: (result) {
          final words = result.recognizedWords.trim();
          if (words.isEmpty || !mounted) return;
          var recognizedText = words;
          if (wakeMode) {
            final wakeQuery = extractAstroWakeQuery(words);
            if (wakeQuery == null && !_wakeArmed) {
              if (result.finalResult) {
                unawaited(_restartWakeListening(controller, submitQuery));
              }
              return;
            }
            if (wakeQuery != null) {
              if (wakeQuery.isEmpty) {
                _wakeArmed = true;
                if (result.finalResult) {
                  setState(
                    () => _speechError = 'Astro is awake. Ask your question.',
                  );
                  unawaited(_restartWakeListening(controller, submitQuery));
                }
                return;
              }
              recognizedText = wakeQuery;
              _wakeArmed = false;
              _wakeMode = false;
              setState(() => _speechError = null);
            } else if (_wakeArmed && result.finalResult) {
              _wakeArmed = false;
              _wakeMode = false;
            }
          } else if (identical(controller, _query)) {
            recognizedText = extractAstroWakeQuery(words) ?? words;
          }
          final value = identical(controller, _action)
              ? recognizedText
                    .toLowerCase()
                    .replaceAll(RegExp(r'[^a-z0-9]+'), '_')
                    .replaceAll(RegExp(r'^_|_$'), '')
              : recognizedText;
          if (value.isEmpty) return;
          controller.value = TextEditingValue(
            text: value,
            selection: TextSelection.collapsed(offset: value.length),
          );
          if (submitQuery && result.finalResult) _sendQuery();
          setState(() {});
        },
      );
      setState(() {});
    } catch (_) {
      if (mounted) {
        setState(() {
          _wakeMode = false;
          _wakeArmed = false;
          _speechError = 'Could not start speech recognition. Check microphone permission and try again.';
        });
      }
    }
  }

  Future<void> _restartWakeListening(
    TextEditingController controller,
    bool submitQuery,
  ) async {
    try {
      await _speech.stop();
      await Future<void>.delayed(const Duration(milliseconds: 350));
      if (mounted && _wakeMode && !_speech.isListening) {
        await _listenInto(controller, submitQuery: submitQuery, wakeMode: true);
      }
    } catch (_) {
      if (mounted) {
        setState(() {
          _wakeMode = false;
          _speechError = 'Astro could not keep voice listening active.';
        });
      }
    }
  }

  Future<void> _openAuth() async {
    if (_signedIn) return;

    final email = TextEditingController();
    final password = TextEditingController();
    final confirmPassword = TextEditingController();
    var registering = false;
    var submitting = false;
    String? authError;
    String? authNotice;
    final result = await showDialog<String>(
      context: context,
      builder: (dialogContext) => StatefulBuilder(
        builder: (context, setDialogState) => AlertDialog(
          title: Text(
            registering ? 'Create your Astro account' : 'Log in to Astro',
          ),
          content: SizedBox(
            width: 420,
            child: SingleChildScrollView(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  SegmentedButton<bool>(
                    segments: const [
                      ButtonSegment(value: false, label: Text('Log in')),
                      ButtonSegment(value: true, label: Text('Register')),
                    ],
                    selected: {registering},
                    onSelectionChanged: (selection) {
                      setDialogState(() {
                        registering = selection.first;
                        authError = null;
                        authNotice = null;
                      });
                    },
                  ),
                  if (!_authConfigured) ...[
                    const SizedBox(height: 14),
                    const _MessageBox(
                      text: 'Sign-in and registration are not available in this app right now. Please contact Astro support.',
                      isError: true,
                    ),
                  ],
                  const SizedBox(height: 14),
                  TextField(
                    key: const Key('auth-email-field'),
                    controller: email,
                    enabled: _authConfigured && !submitting,
                    keyboardType: TextInputType.emailAddress,
                    autofillHints: const [AutofillHints.email],
                    decoration: const InputDecoration(labelText: 'Email'),
                  ),
                  const SizedBox(height: 12),
                  TextField(
                    key: const Key('auth-password-field'),
                    controller: password,
                    enabled: _authConfigured && !submitting,
                    obscureText: true,
                    autofillHints: registering
                        ? const [AutofillHints.newPassword]
                        : const [AutofillHints.password],
                    decoration: const InputDecoration(labelText: 'Password'),
                  ),
                  if (registering) ...[
                    const SizedBox(height: 12),
                    TextField(
                      key: const Key('auth-confirm-password-field'),
                      controller: confirmPassword,
                      enabled: _authConfigured && !submitting,
                      obscureText: true,
                      autofillHints: const [AutofillHints.newPassword],
                      decoration: const InputDecoration(
                        labelText: 'Confirm password',
                      ),
                    ),
                  ],
                  if (authError != null) ...[
                    const SizedBox(height: 12),
                    Text(authError!, style: const TextStyle(color: _coral)),
                  ],
                  if (authNotice != null) ...[
                    const SizedBox(height: 12),
                    Text(
                      authNotice!,
                      style: const TextStyle(color: _ink, height: 1.4),
                    ),
                  ],
                ],
              ),
            ),
          ),
          actions: [
            TextButton(
              onPressed: submitting ? null : () => Navigator.pop(dialogContext),
              child: const Text('Cancel'),
            ),
            FilledButton(
              key: const Key('auth-submit-button'),
              onPressed: !_authConfigured || submitting
                  ? null
                  : () async {
                      final address = email.text.trim();
                      if (address.isEmpty || password.text.isEmpty) {
                        setDialogState(
                          () => authError = 'Enter your email and password.',
                        );
                        return;
                      }
                      if (registering &&
                          password.text != confirmPassword.text) {
                        setDialogState(
                          () => authError = 'The passwords do not match.',
                        );
                        return;
                      }

                      setDialogState(() {
                        submitting = true;
                        authError = null;
                        authNotice = null;
                      });
                      try {
                        if (registering) {
                          final response = await Supabase.instance.client.auth
                              .signUp(email: address, password: password.text);
                          if (response.session == null) {
                            if (dialogContext.mounted) {
                              setDialogState(() {
                                submitting = false;
                                authNotice = 'Check your email for a confirmation link, then log in.';
                              });
                            }
                            return;
                          }
                        } else {
                          await Supabase.instance.client.auth
                              .signInWithPassword(
                                email: address,
                                password: password.text,
                              );
                        }
                        if (dialogContext.mounted) {
                          Navigator.pop(dialogContext, 'authenticated');
                        }
                      } on AuthException catch (error) {
                        if (dialogContext.mounted) {
                          setDialogState(() {
                            submitting = false;
                            authError = error.message;
                          });
                        }
                      } catch (_) {
                        if (dialogContext.mounted) {
                          setDialogState(() {
                            submitting = false;
                            authError = registering
                                ? 'Account registration failed. Please try again.'
                                : 'Log in failed. Check your connection and try again.';
                          });
                        }
                      }
                    },
              child: submitting
                  ? const SizedBox.square(
                      dimension: 18,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : Text(registering ? 'Create account' : 'Log in'),
            ),
          ],
        ),
      ),
    );
    email.dispose();
    password.dispose();
    confirmPassword.dispose();
    if (result != null && mounted) {
      setState(() {});
    }
  }

  Future<void> _signOut() async {
    if (!_signedIn) return;
    final session = Supabase.instance.client.auth.currentSession;
    if (session != null) {
      try {
        await _client.revokeDevice(session.accessToken);
      } catch (_) {
        // Supabase sign-out still clears the browser/app session locally.
      }
    }
    await Supabase.instance.client.auth.signOut();
    if (!mounted) return;
    setState(() {
      _signedIn = false;
      _deviceId = '';
      _secret = '';
      _answer = null;
    });
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    body: SafeArea(
      child: LayoutBuilder(
        builder: (context, constraints) {
          final wide = constraints.maxWidth >= 900;
          return Column(
            children: [
              _buildHeader(wide),
              Expanded(
                child: SingleChildScrollView(
                  padding: EdgeInsets.fromLTRB(
                    wide ? 32 : 18,
                    8,
                    wide ? 32 : 18,
                    28,
                  ),
                  child: Center(
                    child: ConstrainedBox(
                      constraints: const BoxConstraints(maxWidth: 1320),
                      child: wide
                          ? kIsWeb
                                ? SizedBox(
                                    width: 760,
                                    child: _buildVoicePanel(),
                                  )
                                : Row(
                                    crossAxisAlignment:
                                        CrossAxisAlignment.start,
                                    children: [
                                      Expanded(
                                        flex: 6,
                                        child: _buildVoicePanel(),
                                      ),
                                      const SizedBox(width: 18),
                                      Expanded(
                                        flex: 5,
                                        child: _buildDevicePanel(),
                                      ),
                                    ],
                                  )
                          : Column(
                              children: [
                                _buildVoicePanel(),
                                if (!kIsWeb) ...[
                                  const SizedBox(height: 16),
                                  _buildDevicePanel(),
                                ],
                              ],
                            ),
                    ),
                  ),
                ),
              ),
            ],
          );
        },
      ),
    ),
  );

  Widget _buildHeader(bool wide) => Padding(
    padding: EdgeInsets.fromLTRB(wide ? 32 : 18, 18, wide ? 32 : 18, 18),
    child: Row(
      children: [
        Container(
          width: 42,
          height: 42,
          decoration: BoxDecoration(
            color: _ink,
            borderRadius: BorderRadius.circular(7),
          ),
          child: const Icon(Icons.graphic_eq, color: _green, size: 25),
        ),
        const SizedBox(width: 12),
        const Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'ASTRO',
              style: TextStyle(
                color: _ink,
                fontSize: 16,
                fontWeight: FontWeight.w900,
              ),
            ),
            Text(
              'BY ASTROSOFTWARE',
              style: TextStyle(
                color: _muted,
                fontSize: 10,
                fontWeight: FontWeight.w700,
              ),
            ),
          ],
        ),
        const Spacer(),
        IconButton(
          tooltip: 'Clear chat',
          onPressed: _clearChat,
          icon: const Icon(Icons.cleaning_services_outlined, size: 18),
          style: IconButton.styleFrom(
            backgroundColor: Colors.white,
            foregroundColor: _ink,
          ),
        ),
        const SizedBox(width: 8),
        FilledButton.tonalIcon(
          key: const Key('auth-open-button'),
          onPressed: _signedIn ? _signOut : _openAuth,
          icon: Icon(_signedIn ? Icons.logout : Icons.person_outline, size: 18),
          label: Text(_signedIn ? 'Sign out' : 'Sign in'),
        ),
      ],
    ),
  );

  Widget _buildVoicePanel() => _ToolPanel(
    icon: Icons.graphic_eq,
    eyebrow: 'KNOWLEDGE',
    title: 'Ask Astro',
    trailing: DropdownButton<String>(
      value: _language,
      underline: const SizedBox.shrink(),
      borderRadius: BorderRadius.circular(6),
      items: const [
        DropdownMenuItem(value: 'en', child: Text('English')),
        DropdownMenuItem(value: 'lug', child: Text('Luganda')),
        DropdownMenuItem(value: 'nyn', child: Text('Runyoro')),
        DropdownMenuItem(value: 'auto', child: Text('Auto-detect')),
      ],
      onChanged: (value) => setState(() => _language = value ?? 'en'),
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const Text('QUERY TEXT', style: _fieldLabel),
        const SizedBox(height: 8),
        Row(
          children: [
            const Text('ANSWER STYLE', style: _fieldLabel),
            const SizedBox(width: 8),
            DropdownButton<String>(
              key: const Key('response-style-dropdown'),
              value: _responseStyle,
              underline: const SizedBox.shrink(),
              items: const [
                DropdownMenuItem(value: 'simple', child: Text('Simple')),
                DropdownMenuItem(value: 'balanced', child: Text('Balanced')),
                DropdownMenuItem(value: 'technical', child: Text('Technical')),
              ],
              onChanged: (value) {
                if (value != null) setState(() => _responseStyle = value);
              },
            ),
          ],
        ),
        const SizedBox(height: 8),
        if (_wakeMode) ...[
          Row(
            children: [
              Icon(
                _wakeArmed ? Icons.graphic_eq : Icons.hearing,
                size: 16,
                color: _muted,
              ),
              const SizedBox(width: 6),
              Expanded(
                child: Text(
                  _wakeArmed ? 'Astro is awake. Ask your question.' : 'Astro is listening for “Hey Astro” while this app stays open.',
                  style: const TextStyle(color: _muted, fontSize: 12),
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
        ],
        TextField(
          key: const Key('voice-query-field'),
          controller: _query,
          minLines: 4,
          maxLines: 6,
          maxLength: 4000,
          textCapitalization: TextCapitalization.sentences,
          decoration: InputDecoration(
            hintText: 'Type or speak a question',
            counterText: '',
            suffixIcon: IconButton(
              key: const Key('voice-mic-button'),
              tooltip: 'Say Hey Astro to wake Astro, or tap to stop listening',
              onPressed: () =>
                  _listenInto(_query, submitQuery: true, wakeMode: true),
              icon: Icon(_speech.isListening ? Icons.stop_circle : Icons.mic),
            ),
          ),
          onSubmitted: (_) => _sendQuery(),
        ),
        const SizedBox(height: 8),
        const Text('TRY A STARTER', style: _fieldLabel),
        const SizedBox(height: 4),
        Wrap(
          spacing: 6,
          runSpacing: 0,
          children: [
            for (final entry in _starterPrompts.entries)
              ActionChip(
                key: Key(
                  'starter-prompt-${entry.key.toLowerCase().replaceAll(' ', '-')}',
                ),
                label: Text(entry.key),
                onPressed: () {
                  _query.value = TextEditingValue(
                    text: entry.value,
                    selection: TextSelection.collapsed(
                      offset: entry.value.length,
                    ),
                  );
                },
              ),
          ],
        ),
        const SizedBox(height: 12),
        const Text(
          'Voice recognition may use your device or browser speech service. Chat messages may be sent to the configured model and moderation providers. Avoid sharing passwords or highly sensitive details.',
          style: TextStyle(color: _muted, fontSize: 12, height: 1.4),
        ),
        const SizedBox(height: 12),
        Align(
          alignment: Alignment.centerRight,
          child: FilledButton.icon(
            key: const Key('send-query-button'),
            onPressed: _queryBusy ? null : _sendQuery,
            icon: _queryBusy
                ? const SizedBox.square(
                    dimension: 16,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : const Icon(Icons.arrow_upward, size: 18),
            label: Text(_queryBusy ? 'Thinking' : 'Send query'),
            style: FilledButton.styleFrom(
              backgroundColor: _ink,
              foregroundColor: Colors.white,
              padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 14),
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(6),
              ),
            ),
          ),
        ),
        if (_speechError != null) ...[
          const SizedBox(height: 10),
          _MessageBox(text: _speechError!, isError: true),
        ],
        if (_queryError != null) ...[
          const SizedBox(height: 12),
          _MessageBox(text: _queryError!, isError: true),
        ],
        if (_chatMessages.isNotEmpty || _answer != null || _queryBusy) ...[
          const SizedBox(height: 18),
          const Divider(color: _line),
          const SizedBox(height: 12),
          if (_chatMessages.isNotEmpty) ...[
            for (final message in _chatMessages.take(
              _answer != null && _chatMessages.last['role'] == 'assistant'
                  ? _chatMessages.length - 1
                  : _chatMessages.length,
            ))
              Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: Align(
                  alignment: message['role'] == 'user'
                      ? Alignment.centerRight
                      : Alignment.centerLeft,
                  child: ConstrainedBox(
                    constraints: const BoxConstraints(maxWidth: 620),
                    child: _MessageBox(
                      text: message['text'] ?? '',
                      isError: false,
                    ),
                  ),
                ),
              ),
          ],
          if (_queryBusy && _answer == null) ...[
            const Padding(
              padding: EdgeInsets.symmetric(vertical: 8),
              child: Row(
                children: [
                  SizedBox.square(
                    dimension: 16,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  ),
                  SizedBox(width: 10),
                  Text('Astro is thinking...', style: TextStyle(color: _muted)),
                ],
              ),
            ),
          ],
          if (_answer != null) ...[
            Row(
              children: [
                const Text('RESPONSE', style: _fieldLabel),
                const Spacer(),
                if (_signedIn)
                  const Padding(
                    padding: EdgeInsets.only(right: 6),
                    child: Icon(
                      Icons.verified_user_outlined,
                      size: 16,
                      color: _muted,
                    ),
                  ),
                IconButton(
                  tooltip: 'Read response aloud',
                  onPressed: _speakAnswer,
                  icon: const Icon(Icons.volume_up_outlined, size: 18),
                ),
                if (_answerSource != null) _SourceTag(source: _answerSource!),
              ],
            ),
            const SizedBox(height: 8),
            AnimatedSwitcher(
              duration: const Duration(milliseconds: 180),
              child: SelectableText(
                _answer!,
                key: ValueKey(_answer),
                style: const TextStyle(color: _ink, fontSize: 16, height: 1.5),
              ),
            ),
          ],
        ],
      ],
    ),
  );

  Widget _buildDevicePanel() => _ToolPanel(
    icon: Icons.devices_other,
    eyebrow: 'AUTHORIZED CONTROL',
    title: 'Device command',
    trailing: const Icon(Icons.shield_outlined, color: _muted, size: 20),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const Text('TARGET', style: _fieldLabel),
        const SizedBox(height: 8),
        TextField(
          key: const Key('device-target-field'),
          controller: _target,
          decoration: const InputDecoration(hintText: 'e.g. living-room-light'),
        ),
        const SizedBox(height: 14),
        const Text('ACTION', style: _fieldLabel),
        const SizedBox(height: 8),
        TextField(
          key: const Key('device-action-field'),
          controller: _action,
          decoration: InputDecoration(
            hintText: 'e.g. set_state',
            suffixIcon: IconButton(
              key: const Key('voice-action-mic-button'),
              tooltip: 'Dictate device action',
              onPressed: () => _listenInto(_action),
              icon: Icon(_speech.isListening ? Icons.stop_circle : Icons.mic),
            ),
          ),
        ),
        const SizedBox(height: 14),
        const Text('PARAMETERS (JSON)', style: _fieldLabel),
        const SizedBox(height: 8),
        TextField(
          controller: _parameters,
          minLines: 2,
          maxLines: 4,
          autocorrect: false,
          enableSuggestions: false,
          style: const TextStyle(fontFamily: 'monospace', fontSize: 13),
          decoration: const InputDecoration(hintText: '{"enabled": true}'),
        ),
        const SizedBox(height: 14),
        FilledButton.icon(
          key: const Key('send-command-button'),
          onPressed: _commandBusy ? null : _sendCommand,
          icon: _commandBusy
              ? const SizedBox.square(
                  dimension: 16,
                  child: CircularProgressIndicator(strokeWidth: 2),
                )
              : const Icon(Icons.lock_open, size: 18),
          label: Text(_commandBusy ? 'Sending' : 'Review and send'),
          style: FilledButton.styleFrom(
            backgroundColor: _coral,
            foregroundColor: Colors.white,
            padding: const EdgeInsets.symmetric(vertical: 14),
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(6),
            ),
          ),
        ),
        if (_commandError != null) ...[
          const SizedBox(height: 12),
          _MessageBox(text: _commandError!, isError: true),
        ],
        if (_commandResult != null) ...[
          const SizedBox(height: 12),
          _MessageBox(text: _commandResult!, isError: false),
        ],
        const SizedBox(height: 12),
        const Text(
          'Commands are signed per request and still require server-side scope, target, and action authorization.',
          style: TextStyle(color: _muted, fontSize: 12, height: 1.45),
        ),
      ],
    ),
  );
}

class _ToolPanel extends StatelessWidget {
  const _ToolPanel({
    required this.icon,
    required this.eyebrow,
    required this.title,
    required this.child,
    this.trailing,
  });

  final IconData icon;
  final String eyebrow;
  final String title;
  final Widget child;
  final Widget? trailing;

  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.all(20),
    decoration: BoxDecoration(
      color: Colors.white,
      borderRadius: BorderRadius.circular(7),
      border: Border.all(color: _line),
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Row(
          children: [
            Icon(icon, color: _coral, size: 19),
            const SizedBox(width: 8),
            Text(eyebrow, style: _fieldLabel),
            const Spacer(),
            ?trailing,
          ],
        ),
        const SizedBox(height: 8),
        Text(title, style: Theme.of(context).textTheme.headlineSmall),
        const SizedBox(height: 18),
        child,
      ],
    ),
  );
}

class _MessageBox extends StatelessWidget {
  const _MessageBox({required this.text, required this.isError});

  final String text;
  final bool isError;

  @override
  Widget build(BuildContext context) => Container(
    width: double.infinity,
    padding: const EdgeInsets.all(12),
    decoration: BoxDecoration(
      color: isError ? const Color(0xFFFFF0EC) : const Color(0xFFF3F8EC),
      borderRadius: BorderRadius.circular(6),
      border: Border.all(color: isError ? const Color(0xFFF1C7BA) : _line),
    ),
    child: SelectableText(
      text,
      style: TextStyle(
        color: isError ? const Color(0xFF8F3F2B) : _ink,
        fontSize: 13,
        height: 1.45,
      ),
    ),
  );
}

class _SourceTag extends StatelessWidget {
  const _SourceTag({required this.source});

  final String source;

  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 5),
    decoration: BoxDecoration(
      color: const Color(0xFFF0F3EF),
      borderRadius: BorderRadius.circular(4),
    ),
    child: Text(
      source.toUpperCase(),
      style: const TextStyle(
        color: _muted,
        fontSize: 9,
        fontWeight: FontWeight.w800,
      ),
    ),
  );
}
