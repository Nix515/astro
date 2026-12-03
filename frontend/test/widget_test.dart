// This is a basic Flutter widget test.
//
// To perform an interaction with a widget in your test, use the WidgetTester
// utility in the flutter_test package. For example, you can send tap and scroll
// gestures. You can also use WidgetTester to find child widgets in the widget
// tree, read text, and verify that the values of widget properties are correct.

import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:astro_control/main.dart';
import 'package:astro_control/voice/wake_phrase.dart';

void main() {
  test(
    'recognizes the Astro wake phrase without mistaking ordinary speech',
    () {
      expect(
        extractAstroWakeQuery('Hey Astro, what time is it?'),
        'what time is it?',
      );
      expect(extractAstroWakeQuery('hey astro'), '');
      expect(
        extractAstroWakeQuery('Um, hay astra, what time is it?'),
        'what time is it?',
      );
      expect(extractAstroWakeQuery('Hey, as tro, help me'), 'help me');
      expect(
        extractAstroWakeQuery('Hi Astro, tell me a joke'),
        'tell me a joke',
      );
      expect(extractAstroWakeQuery('I heard of Astro yesterday'), isNull);
      expect(extractAstroWakeQuery('Hey, ask Astro tomorrow'), isNull);
      expect(isRecoverableWakeSpeechError('error_no_match'), isTrue);
      expect(isRecoverableWakeSpeechError('error_no_speech'), isTrue);
      expect(isRecoverableWakeSpeechError('not-allowed'), isFalse);
    },
  );

  testWidgets('shows voice query and authorized device controls', (
    tester,
  ) async {
    await tester.pumpWidget(const AstroApp());

    expect(find.text('Ask Astro'), findsOneWidget);
    expect(find.text('Device command'), findsOneWidget);
    expect(find.text('Auto-detect'), findsOneWidget);
    expect(find.text('BY ASTROSOFTWARE'), findsOneWidget);
    expect(find.byKey(const Key('response-style-dropdown')), findsOneWidget);
    expect(
      find.byKey(const Key('starter-prompt-explain-simply')),
      findsOneWidget,
    );
    expect(find.text('Online'), findsNothing);
    expect(find.byTooltip('Check backend connection'), findsNothing);
    expect(find.byKey(const Key('send-query-button')), findsOneWidget);
    expect(find.byKey(const Key('send-command-button')), findsOneWidget);

    final starterPrompt = find.byKey(
      const Key('starter-prompt-explain-simply'),
    );
    await tester.ensureVisible(starterPrompt);
    await tester.tap(starterPrompt);
    await tester.pump();
    final queryField = tester.widget<TextField>(
      find.byKey(const Key('voice-query-field')),
    );
    expect(
      queryField.controller!.text,
      'Explain a confusing topic in simple terms.',
    );

    final responseStyle = find.byKey(const Key('response-style-dropdown'));
    await tester.ensureVisible(responseStyle);
    await tester.tap(responseStyle);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Technical').last);
    await tester.pumpAndSettle();
    final styleDropdown = tester.widget<DropdownButton<String>>(
      find.byKey(const Key('response-style-dropdown')),
    );
    expect(styleDropdown.value, 'technical');
  });

  testWidgets('opens login and registration when auth is unavailable', (
    tester,
  ) async {
    await tester.pumpWidget(const AstroApp());
    await tester.tap(find.byKey(const Key('auth-open-button')));
    await tester.pumpAndSettle();

    expect(find.text('Log in to Astro'), findsOneWidget);
    expect(find.byKey(const Key('auth-email-field')), findsOneWidget);
    expect(
      find.textContaining('Please contact Astro support.'),
      findsOneWidget,
    );
    expect(
      tester
          .widget<FilledButton>(find.byKey(const Key('auth-submit-button')))
          .onPressed,
      isNull,
    );

    await tester.tap(find.text('Register'));
    await tester.pumpAndSettle();
    expect(
      find.byKey(const Key('auth-confirm-password-field')),
      findsOneWidget,
    );
  });
}
