// This is a basic Flutter widget test.
//
// To perform an interaction with a widget in your test, use the WidgetTester
// utility in the flutter_test package. For example, you can send tap and scroll
// gestures. You can also use WidgetTester to find child widgets in the widget
// tree, read text, and verify that the values of widget properties are correct.

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:astro_control/main.dart';
import 'package:astro_control/voice/wake_phrase.dart';

void main() {
  test('recognizes the Astro wake phrase without mistaking ordinary speech', () {
    expect(extractAstroWakeQuery('Hey Astro, what time is it?'), 'what time is it?');
    expect(extractAstroWakeQuery('hey astro'), '');
    expect(extractAstroWakeQuery('I heard of Astro yesterday'), isNull);
  });

  testWidgets('shows voice query and authorized device controls', (tester) async {
    await tester.pumpWidget(const AstroApp());

    expect(find.text('Ask Astro'), findsOneWidget);
    expect(find.text('Device command'), findsOneWidget);
    expect(find.text('Auto-detect'), findsOneWidget);
    expect(find.text('BY ASTROSOFTWARE'), findsOneWidget);
    expect(find.byKey(const Key('send-query-button')), findsOneWidget);
    expect(find.byKey(const Key('send-command-button')), findsOneWidget);
  });

  testWidgets('requires credentials before sending a query', (tester) async {
    await tester.pumpWidget(const AstroApp());
    await tester.tap(find.byKey(const Key('send-query-button')));
    await tester.pumpAndSettle();

    expect(
      find.text('Account sign-in is not configured for this deployment.'),
      findsOneWidget,
    );
  });
}
