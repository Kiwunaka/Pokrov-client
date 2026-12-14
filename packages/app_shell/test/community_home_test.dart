import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:pokrov_app_shell/app_shell.dart';
import 'package:pokrov_core_domain/core_domain.dart';

const _channel = MethodChannel('space.pokrov/runtime_engine');
const _key = 'trojan://fixture@home.example.invalid:443#Home';

void main() {
  final primary = find.byKey(const ValueKey('primary-connect-action'));
  final profile = find.byKey(const ValueKey('home-community-profile'));
  final hub = find.byKey(const ValueKey('profile-import-hub-sheet'));

  Future<List<String>> openHome(
    WidgetTester tester, {
    HostPlatform platform = HostPlatform.android,
    Size size = const Size(360, 720),
    bool available = true,
    bool running = false,
    CommunityQrScanner? scan,
    Future<String> Function(Uri)? fetch,
  }) async {
    await tester.binding.setSurfaceSize(size);
    addTearDown(() => tester.binding.setSurfaceSize(null));
    final calls = <String>[];
    final messenger =
        TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(_channel, (call) async {
      calls.add(call.method);
      final phase = switch (call.method) {
        'runtimeEngine.initialize' => 'initialized',
        'runtimeEngine.stageManagedProfile' => 'configStaged',
        'runtimeEngine.connect' => 'running',
        'runtimeEngine.disconnect' => 'initialized',
        _ => running
            ? 'running'
            : available
                ? 'artifactReady'
                : 'artifactMissing',
      };
      return <String, Object?>{
        'phase': phase,
        if (phase == 'running')
          'hostDiagnostics': const {
            'health': 'healthy',
            'dnsStatus': 'healthy',
            'uplinkStatus': 'healthy',
          },
        'supportsLiveConnect': available,
        'canInitialize': available,
        'canConnect': phase == 'configStaged' || phase == 'running',
        if (phase == 'configStaged' || phase == 'running')
          'stagedConfigPath': '/fixture/local.json',
        'message': '',
      };
    });
    addTearDown(() => messenger.setMockMethodCallHandler(_channel, null));
    await tester.pumpWidget(PokrovSeedApp(
      appContext: buildSeedAppContext(hostPlatform: platform),
      communityQrScanner: scan,
      communitySubscriptionFetcher: fetch,
    ));
    await tester.pumpAndSettle();
    return calls;
  }

  Future<void> tap(WidgetTester tester, Finder action) async {
    await tester.ensureVisible(action);
    await tester.pumpAndSettle();
    await tester.tap(action);
    await tester.pumpAndSettle();
  }

  Future<void> submit(WidgetTester tester, String text) async {
    await tester.enterText(
      find.byKey(const ValueKey('profile-redeem-code-field')),
      text,
    );
    await tap(tester, find.byKey(const ValueKey('profile-redeem-submit')));
  }

  testWidgets('community Home imports before offering a real connection',
      (tester) async {
    final calls = await openHome(tester);
    expect(
        find.byKey(const ValueKey('first-launch-choice-screen')), findsNothing);
    expect(find.textContaining('0 дней доступа'), findsNothing);
    expect(find.text('Добавить профиль'), findsOneWidget);
    expect(find.text('Подключиться'), findsNothing);
    await tap(tester, primary);
    expect(hub, findsOneWidget);
    expect(calls, ['runtimeEngine.snapshot']);
    await tap(tester, find.byKey(const ValueKey('import-hub-key-action')));
    await submit(tester, _key);
    expect(find.descendant(of: profile, matching: find.text('Home')),
        findsOneWidget);
    expect(find.textContaining('fixture@'), findsNothing);
    expect(find.text('Подключиться'), findsOneWidget);
    expect(find.text('Включено'), findsNothing);
    expect(calls, ['runtimeEngine.snapshot']);

    await tap(tester, primary);
    expect(calls, [
      'runtimeEngine.snapshot',
      'runtimeEngine.initialize',
      'runtimeEngine.stageManagedProfile',
      'runtimeEngine.connect',
    ]);
    expect(find.text('Включено'), findsOneWidget);
    expect(find.text('Отключить'), findsOneWidget);
    await tap(tester, profile);
    expect(find.byKey(const ValueKey('profile-section-plan-access')),
        findsOneWidget);
  });

  testWidgets('community Home retries a failed import without exposing a URL',
      (tester) async {
    var scanned = 0;
    final calls = await openHome(tester, available: false, scan: (_) async {
      scanned++;
      return scanned == 1
          ? 'not a key'
          : '${_key.split('#').first}#${Uri.encodeComponent('https://example.invalid/private?token=secret')}';
    });
    final qr = find.byKey(const ValueKey('import-hub-qr-action'));
    await tap(tester, primary);
    await tap(tester, qr);
    expect(profile, findsNothing);
    expect(find.byType(SnackBar), findsOneWidget);
    expect(find.text('Добавить профиль'), findsOneWidget);

    await tap(tester, primary);
    await tap(tester, qr);
    expect(scanned, 2);
    expect(profile, findsOneWidget);
    expect(find.textContaining('secret'), findsNothing);
    expect(find.textContaining('https://'), findsNothing);
    expect(find.text('Пока недоступно'), findsOneWidget);
    expect(find.text('Подключиться'), findsNothing);
    expect(find.text('Включено'), findsNothing);
    await tap(tester, primary);
    expect(calls, ['runtimeEngine.snapshot']);
  });

  testWidgets('community Home can disconnect even without a saved profile',
      (tester) async {
    final calls = await openHome(tester, running: true);
    expect(find.text('Отключить'), findsOneWidget);
    await tap(tester, primary);
    expect(calls, contains('runtimeEngine.disconnect'));
    expect(hub, findsNothing);
    expect(find.text('Добавить профиль'), findsOneWidget);
  });

  for (final platform in [HostPlatform.android, HostPlatform.windows]) {
    testWidgets('community Home imports on a narrow ${platform.name} screen',
        (tester) async {
      const url = 'https://example.invalid/private?token=secret';
      final requested = <Uri>[];
      await openHome(
        tester,
        platform: platform,
        size: platform == HostPlatform.android
            ? const Size(320, 568)
            : const Size(480, 610),
        fetch: (uri) async {
          requested.add(uri);
          return _key;
        },
      );
      expect(find.text('Добавить профиль'), findsOneWidget);
      await tap(tester, primary);
      await tap(
          tester, find.byKey(const ValueKey('import-hub-subscription-action')));
      await submit(tester, url);
      expect(requested, [Uri.parse(url)]);
      expect(profile, findsOneWidget);
      expect(find.textContaining('secret'), findsNothing);
      expect(find.textContaining('https://'), findsNothing);
      expect(tester.takeException(), isNull);
    });
  }
}
