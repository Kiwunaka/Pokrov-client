import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:pokrov_app_shell/app_shell.dart';
import 'package:pokrov_core_domain/core_domain.dart';

void main() {
  const storage = MethodChannel('plugins.flutter.io/path_provider');
  const runtime = MethodChannel('space.pokrov/runtime_engine');
  final work = find.byKey(const ValueKey('profile-local-profile-work'));
  final home = find.byKey(const ValueKey('profile-local-profile-home'));
  final remove = find.byKey(const ValueKey('profile-remove-local-profile'));
  late Directory directory;
  late File file;
  late String storagePath;
  late int accesses;
  Completer<void>? holdNext;

  setUp(() {
    final messenger =
        TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    directory = Directory.systemTemp.createTempSync('pokrov-profile-test-');
    file = File('${directory.path}/open-client-local-profile.json');
    storagePath = directory.path;
    accesses = 0;
    holdNext = null;
    messenger.setMockMethodCallHandler(storage, (call) async {
      accesses++;
      final gate = holdNext;
      holdNext = null;
      final path = storagePath;
      if (gate != null) await gate.future;
      return path;
    });
    messenger.setMockMethodCallHandler(
        runtime,
        (call) async => {
              'phase': 'artifactMissing',
              'canConnect': false,
              'message': '',
            });
    addTearDown(() {
      messenger.setMockMethodCallHandler(storage, null);
      messenger.setMockMethodCallHandler(runtime, null);
      directory.deleteSync(recursive: true);
    });
  });

  // Actual file I/O advances outside the widget tester's fake clock.
  Future<void> waitFor(WidgetTester tester, Finder result) async {
    final timer = Stopwatch()..start();
    while (result.evaluate().isEmpty &&
        timer.elapsed < const Duration(seconds: 5)) {
      await tester.runAsync(
          () => Future<void>.delayed(const Duration(milliseconds: 2)));
      await tester.pump();
    }
    expect(result, findsOneWidget);
    await tester.pumpAndSettle();
  }

  Future<void> openProfiles(WidgetTester tester) async {
    await tester.pumpWidget(PokrovSeedApp(
      appContext: buildSeedAppContext(hostPlatform: HostPlatform.android),
      communityQrScanner: (_) async =>
          'trojan://fixture@work.example.invalid:443#Work',
    ));
    await tester.pumpAndSettle();
    await waitFor(tester, find.byKey(const ValueKey('home-community-profile')));
    await tester.tap(find.byKey(const ValueKey('nav-profile')));
    await tester.pumpAndSettle();
  }

  Future<void> tapRow(WidgetTester tester, Finder row) async {
    await tester.dragUntilVisible(
        row, find.byType(Scrollable).first, const Offset(0, -130),
        maxIteration: 12);
    await tester.pumpAndSettle();
    await tester.tap(row);
    await tester.pumpAndSettle();
  }

  void seed(List<String> names) {
    file.writeAsStringSync(jsonEncode({
      'schema': 2,
      'active_profile_name': names.first,
      'profiles': [
        for (final name in names)
          {
            'profile_name': name,
            'display_name': name == 'open-client-work' ? 'Work' : name,
            'config_payload': '{}',
            'source_kind': 'single_key',
          },
      ],
    }));
  }

  for (final last in [false, true]) {
    testWidgets(
        'slow selection cannot undo removal of the ${last ? "last" : "selected"} profile',
        (tester) async {
      seed([if (!last) 'home', 'work']);
      await openProfiles(tester);
      final reads = accesses;
      final gate = Completer<void>();
      holdNext = gate;
      try {
        await tapRow(tester, work);
        expect(accesses, reads + 1);
        expect(find.descendant(of: work, matching: find.text('Active')),
            findsOneWidget);
        await tapRow(tester, remove);
        expect(work, findsNothing);
        expect(accesses, reads + 1,
            reason:
                'The removal must wait behind the delayed selection on disk, not on screen.');
      } finally {
        gate.complete();
      }
      await waitFor(tester, find.byType(SnackBar));
      expect(accesses, reads + 2);
      if (last) {
        expect(file.existsSync(), isFalse);
      } else {
        expect(
            jsonDecode(file.readAsStringSync())['active_profile_name'], 'home');
        await tester.pumpWidget(const SizedBox.shrink());
        await tester.pumpAndSettle();
        await openProfiles(tester);
        await tester.dragUntilVisible(
            home, find.byType(Scrollable).first, const Offset(0, -130),
            maxIteration: 12);
        expect(home, findsOneWidget);
        expect(work, findsNothing);
      }
    });
  }

  testWidgets('a delayed failed import cannot undo a newer removal',
      (tester) async {
    // Removing the old profile as its replacement is saving must win.
    seed(['home', 'open-client-work']);
    await openProfiles(tester);
    final gate = Completer<void>();
    holdNext = gate;
    storagePath = file.path;
    final scan = find.byKey(const ValueKey('profile-qr-import-action'));
    final imported =
        find.byKey(const ValueKey('profile-local-profile-open-client-work'));
    try {
      await tapRow(tester, scan);
      expect(imported, findsOneWidget);
      storagePath = directory.path;
      await tapRow(tester, remove);
      expect(imported, findsNothing);
    } finally {
      gate.complete();
    }
    await waitFor(tester, find.byType(SnackBar));
    expect(imported, findsNothing);
    expect(find.textContaining('Профиль добавлен:'), findsNothing);
    expect(file.readAsStringSync(), isNot(contains('open-client-work')));
  });

  testWidgets('one failed file write does not block a subsequent save',
      (tester) async {
    seed(['home']);
    await openProfiles(tester);
    final original = file.readAsStringSync();
    final scan = find.byKey(const ValueKey('profile-qr-import-action'));
    // A regular file cannot be used as the application support directory.
    storagePath = file.path;
    await tapRow(tester, scan);
    await waitFor(tester, find.byType(SnackBar));
    expect(file.readAsStringSync(), original);
    expect(find.textContaining('Профиль добавлен:'), findsNothing);
    expect(find.textContaining('Не удалось сохранить профиль'), findsOneWidget);
    expect(find.byKey(const ValueKey('profile-local-profile-open-client-work')),
        findsNothing);
    expect(find.descendant(of: home, matching: find.text('Active')),
        findsOneWidget);
    ScaffoldMessenger.of(tester.element(find.byType(SnackBar)))
        .removeCurrentSnackBar();
    await tester.pumpAndSettle();
    storagePath = directory.path;
    await tapRow(tester, scan);
    await waitFor(tester, find.byType(SnackBar));
    expect(find.textContaining('Профиль добавлен:'), findsOneWidget);
    expect(jsonDecode(file.readAsStringSync())['active_profile_name'],
        'open-client-work');
  });
}
