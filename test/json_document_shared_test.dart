import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:qfli_json/json/json_document_page.dart';
import 'package:qfli_json/json/json_shared_execution.dart';
import 'package:qfli_json/json/json_toolchain_adapter.dart';
import 'package:qfli_json/json/json_tools.dart';
import 'package:qfli_json/json/json_workbench.dart';
import 'package:qfli_json/main.dart' as product;
import 'package:qfli_studio_core/services/studio_profile.dart';

const _channel = MethodChannel('qfli_json/document_test_shared_worker');
const _sourceKey = Key('json-document-source');
const _emptyOutput = '点击“校验”记录本地校验结果。';

Uint8List _bytes(String source) => Uint8List.fromList(utf8.encode(source));

Map<String, Object?> _valid({String? formatted}) => {
  'valid': true,
  'failure': null,
  'message': null,
  'problems': <Object?>[],
  'formattedBytes': formatted == null ? null : _bytes(formatted),
};

Map<String, Object?> _invalid() => {
  'valid': false,
  'failure': 'invalidJson',
  'message': 'Shared syntax failure.',
  'problems': [
    {
      'message': 'Shared syntax failure.',
      'startOffset': 7,
      'endOffset': 8,
      'line': 2,
      'column': 3,
    },
  ],
  'formattedBytes': null,
};

// These fixtures control native replies, not the product executor. Every page
// request uses the real JsonSharedTask decoder and cancellation state machine.
class _Session {
  _Session(this.request);

  final Map<Object?, Object?> request;
  final execution = Completer<Object?>();
  final cancellation = Completer<Object?>();
  int cancelCount = 0;

  String get action => request['action']! as String;
  String get source => utf8.decode(request['source']! as Uint8List);

  void reply(Object? response) {
    if (response is Exception) {
      execution.completeError(response);
    } else {
      execution.complete(response);
    }
  }

  void stop({String reason = 'cancelled'}) {
    cancellation.complete({
      'confirmedStop': reason == 'cancelled',
      'reason': reason,
    });
  }
}

class _Host {
  final calls = <MethodCall>[];
  final sessions = <_Session>[];

  Future<Object?> handle(MethodCall call) async {
    calls.add(call);
    final arguments = Map<Object?, Object?>.from(call.arguments as Map);
    if (call.method == 'execute') {
      final session = _Session(arguments);
      sessions.add(session);
      return session.execution.future;
    }
    expect(call.method, 'cancel');
    expect(arguments.keys, ['id']);
    final session = sessions.singleWhere(
      (session) => session.request['id'] == arguments['id'],
    );
    session.cancelCount++;
    return session.cancellation.future;
  }

  void finishPending() {
    for (final session in sessions) {
      if (!session.cancellation.isCompleted) session.stop();
      if (!session.execution.isCompleted) {
        session.reply(
          _valid(formatted: session.action == 'format' ? '{}' : null),
        );
      }
    }
  }
}

JsonSourceController _source(WidgetTester tester) =>
    tester.widget<TextField>(find.byKey(_sourceKey)).controller!
        as JsonSourceController;

TextButton _button(WidgetTester tester, String label) =>
    tester.widget<TextButton>(find.widgetWithText(TextButton, label));

String _output(WidgetTester tester) =>
    tester.widget<SelectableText>(find.byType(SelectableText)).data!;

void _expectBusy(WidgetTester tester, bool busy) {
  for (final label in ['校验', '格式化', '键排序']) {
    expect(_button(tester, label).onPressed == null, busy, reason: label);
  }
}

Future<void> _until(
  WidgetTester tester,
  bool Function() ready,
  String description, {
  Duration pumpDuration = const Duration(milliseconds: 20),
}) async {
  for (var attempt = 0; attempt < 200; attempt++) {
    await tester.pump(pumpDuration);
    if (ready()) return;
    await tester.runAsync(
      () => Future<void>.delayed(const Duration(milliseconds: 10)),
    );
  }
  fail('Timed out waiting for $description.');
}

Future<void> _showOutput(WidgetTester tester) async {
  await tester.tap(find.text('输出'));
  await tester.pumpAndSettle();
}

Future<void> _load(
  WidgetTester tester, {
  String source = '{"a":1}',
  bool readOnly = false,
  bool mutateFactoryBytes = false,
  Future<String?> Function(String)? save,
  void Function(Zone, Duration, Timer)? onFormatTimerCreated,
  void Function(Duration)? onFormatTimerFired,
  void Function(JsonOperationTask)? onFormatTaskCreated,
}) async {
  // Retain the existing task zone. Observe the registered timer without
  // changing its deadline or invoking its callback from the test body.
  final formatTaskZone = Zone.current.fork(
    specification: ZoneSpecification(
      createTimer: (self, parent, zone, duration, callback) {
        final onFired = onFormatTimerFired;
        final timer = parent.createTimer(
          zone,
          duration,
          onFired == null
              ? callback
              : () {
                  onFired(duration);
                  callback();
                },
        );
        onFormatTimerCreated?.call(zone, duration, timer);
        return timer;
      },
    ),
  );

  JsonSharedTask start(
    JsonToolchainAction action,
    Uint8List bytes, [
    Duration timeout = const Duration(seconds: 5),
  ]) {
    final task = JsonSharedTask.withChannel(
      action: action,
      sourceBytes: bytes,
      timeout: timeout,
      channel: _channel,
    );
    if (mutateFactoryBytes) bytes.fillRange(0, bytes.length, 0);
    return task;
  }

  await tester.pumpWidget(
    MaterialApp(
      home: JsonDocumentPage.withSharedValidationTaskFactory(
        request: DocumentToolRequest(
          path: '/project/data.json',
          name: 'data.json',
          text: source,
          projectPath: '/project',
          readOnly: readOnly,
          save: save ?? (_) async => null,
        ),
        sharedValidationTaskFactory: (bytes) =>
            start(JsonToolchainAction.validate, bytes),
        formatTaskFactory: (source) => formatTaskZone.run(() {
          final task = JsonOperationTask.withSharedFormatTaskFactory(
            JsonOperation.format,
            source,
            sharedFormatTaskFactory: (bytes, timeout) =>
                start(JsonToolchainAction.format, bytes, timeout),
          );
          onFormatTaskCreated?.call(task);
          return task;
        }),
      ),
    ),
  );
  await _until(
    tester,
    () => _source(tester).lastValidatedSource == source,
    'the independent incremental inspection',
  );
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  late _Host host;

  setUp(() {
    host = _Host();
    messenger.setMockMethodCallHandler(_channel, host.handle);
  });

  tearDown(() async {
    host.finishPending();
    await Future<void>.value();
    messenger.setMockMethodCallHandler(_channel, null);
  });

  test('the actual JSON profile still builds the production document page', () {
    final request = DocumentToolRequest(
      path: '/project/data.json',
      name: 'data.json',
      text: '{}',
      projectPath: '/project',
      readOnly: false,
      save: (_) async => null,
    );
    final page = product.jsonProfile.documentToolBuilder!(request);
    expect(page, isA<JsonDocumentPage>());
    expect((page as JsonDocumentPage).request, same(request));
    expect(product.jsonProfile.toolsTabBuilder, isNotNull);
    expect(product.jsonProfile.codeAnalyzer, isNotNull);
    expect(product.jsonProfile.terminalCommandDelegate, isNotNull);
  });

  test('production source separates shared actions from incremental parsing', () {
    final page = File('lib/json/json_document_page.dart').readAsStringSync();
    expect(page, contains('JsonSharedExecution.isSupportedPlatform'));
    expect(page, contains('JsonSharedExecution.start('));
    expect(page, contains('action: JsonToolchainAction.validate,'));
    expect(page, contains('JsonOperationTask(operation, source)'));
    expect(page, contains('compute(JsonWorkbench.inspect, source)'));
    expect(page, isNot(contains('debugDefaultTargetPlatformOverride')));
  });

  testWidgets('manual validation captures unsaved UTF-8 and waits for shared success', (
    tester,
  ) async {
    await _load(tester, mutateFactoryBytes: true);
    const unsaved = '{"name":"林😀","items":[true,null]}';
    final controller = _source(tester)..text = unsaved;
    await _until(
      tester,
      () => controller.lastValidatedSource == unsaved,
      'the unsaved incremental inspection',
    );
    await _showOutput(tester);
    expect(_output(tester), _emptyOutput);
    final validate = _button(tester, '校验').onPressed!;
    final format = _button(tester, '格式化').onPressed!;
    validate();
    validate();
    format();
    await tester.pump();
    expect(host.sessions, hasLength(1));
    final session = host.sessions.single;
    expect(session.action, 'validate');
    expect(session.source, unsaved);
    expect(session.request['source'], orderedEquals(_bytes(unsaved)));
    expect(session.request['timeoutMs'], 5000);
    expect(session.request['id'], matches(RegExp(r'^[0-9a-f]{32}$')));
    expect(session.request.keys, unorderedEquals(['id', 'action', 'source', 'timeoutMs']));
    _expectBusy(tester, true);
    expect(_output(tester), _emptyOutput);
    controller.selection = const TextSelection.collapsed(offset: 3);
    await tester.pump();
    expect(session.cancelCount, 0);
    session.reply(_valid());
    await _until(
      tester,
      () => _button(tester, '校验').onPressed != null,
      'shared validation and node-count inspection',
    );
    final count = JsonWorkbench.inspect(unsaved).nodes.length;
    expect(_output(tester), endsWith('校验通过：$count 个节点'));
    expect(controller.text, unsaved);
    expect(find.text('data.json •'), findsOneWidget);
    expect(host.calls.map((call) => call.method), ['execute']);
    _expectBusy(tester, false);
  });

  testWidgets('manual output uses shared diagnostics instead of local validity', (
    tester,
  ) async {
    const source = '["😀",\n  null]';
    await _load(tester, source: source);
    await _showOutput(tester);
    await tester.tap(find.text('校验'));
    await tester.pump();
    host.sessions.single.reply(_invalid());
    await _until(
      tester,
      () => _button(tester, '校验').onPressed != null,
      'the shared diagnostic result',
    );
    expect(_output(tester), endsWith('第 2 行，第 3 列：Shared syntax failure.'));
    expect(_output(tester), isNot(contains('校验通过')));
    expect(_source(tester).text, source);
    expect(find.text('JSON 有效'), findsOneWidget);
    expect(host.calls, hasLength(1));
  });

  final validationFailures = <(String, Object, String)>[
    (
      'native unavailability',
      PlatformException(code: 'toolchain_unavailable', message: 'Shared worker unavailable.'),
      'Shared worker unavailable.',
    ),
    (
      'semantic input limit',
      {
        ..._valid(),
        'valid': null,
        'failure': 'inputTooLarge',
        'message': 'Shared byte budget exceeded.',
      },
      'Shared byte budget exceeded.',
    ),
    (
      'malformed native success',
      _valid(formatted: '{}'),
      'The shared JSON worker returned invalid data.',
    ),
  ];
  for (final failure in validationFailures) {
    testWidgets('manual ${failure.$1} never falls back to local success', (tester) async {
      await _load(tester);
      await _showOutput(tester);
      await tester.tap(find.text('校验'));
      await tester.pump();
      host.sessions.single.reply(failure.$2);
      await _until(
        tester,
        () => _button(tester, '校验').onPressed != null,
        failure.$1,
      );
      expect(_output(tester), endsWith(failure.$3));
      expect(_output(tester), isNot(contains('校验通过')));
      expect(_source(tester).text, '{"a":1}');
      _expectBusy(tester, false);
    });
  }

  for (final reason in ['cancelled', 'session_not_active']) {
    testWidgets('edits reject old validation and await $reason cleanup before format', (
      tester,
    ) async {
      const original = '{"a":1}';
      await _load(tester, source: original);
      await _showOutput(tester);
      final validate = _button(tester, '校验').onPressed!;
      final format = _button(tester, '格式化').onPressed!;
      final sort = _button(tester, '键排序').onPressed!;
      validate();
      await tester.pump();
      final session = host.sessions.single;
      final controller = _source(tester);
      controller.text = '{"a":2}';
      controller.text = original;
      validate();
      format();
      sort();
      await tester.pump();
      expect(session.cancelCount, 1);
      expect(host.sessions, hasLength(1));
      _expectBusy(tester, true);
      if (reason == 'session_not_active') {
        session.stop(reason: reason);
      } else {
        session.reply(_valid());
      }
      await tester.pump();
      _expectBusy(tester, true);
      expect(_output(tester), _emptyOutput);
      if (reason == 'session_not_active') {
        session.reply(_valid());
      } else {
        session.stop();
      }
      await _until(
        tester,
        () => _button(tester, '校验').onPressed != null,
        'confirmed cancellation cleanup',
      );
      expect(_output(tester), _emptyOutput);
      expect(controller.text, original);
      await tester.tap(find.text('格式化'));
      await tester.pump();
      expect(host.sessions, hasLength(2));
      final formatter = host.sessions.last;
      expect(formatter.action, 'format');
      expect(formatter.source, original);
      formatter.reply(_valid(formatted: '{\n  "a": 1\n}'));
      await _until(
        tester,
        () => _button(tester, '格式化').onPressed != null,
        'the admitted formatter',
      );
      expect(controller.text, '{\n  "a": 1\n}');
      expect(_output(tester), _emptyOutput);
    });
  }

  testWidgets('unconfirmed validation cleanup retains the gate after late success', (
    tester,
  ) async {
    final saved = <String>[];
    await _load(tester, save: (source) async {
      saved.add(source);
      return null;
    });
    await _showOutput(tester);
    final validate = _button(tester, '校验').onPressed!;
    final format = _button(tester, '格式化').onPressed!;
    final sort = _button(tester, '键排序').onPressed!;
    validate();
    await tester.pump();
    final session = host.sessions.single;
    _source(tester).text = '{"a":2}';
    await tester.pump();
    session.stop(reason: 'stop_unconfirmed');
    await tester.pump();
    expect(_output(tester), contains('JSON worker cleanup was not confirmed.'));
    _expectBusy(tester, true);
    session.reply(_valid());
    validate();
    format();
    sort();
    await tester.pump();
    expect(host.sessions, hasLength(1));
    expect(_output(tester), isNot(contains('校验通过')));
    await tester.tap(find.byTooltip('保存'));
    await tester.pump();
    expect(saved, ['{"a":2}']);
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pump();
    expect(session.cancelCount, 1);
    expect(tester.takeException(), isNull);
  });

  testWidgets('format uses exact shared output, excludes manual work and preserves save', (
    tester,
  ) async {
    final saved = <String>[];
    await _load(
      tester,
      mutateFactoryBytes: true,
      save: (source) async {
        saved.add(source);
        return null;
      },
    );
    const unsaved = '{"name":"林😀","ok":true}';
    const output = '{\n    "name": "林😀",\n    "ok": true\n}\n';
    final controller = _source(tester)..text = unsaved;
    final format = _button(tester, '格式化').onPressed!;
    final validate = _button(tester, '校验').onPressed!;
    final sort = _button(tester, '键排序').onPressed!;
    format();
    validate();
    sort();
    await tester.pump();
    expect(host.sessions, hasLength(1));
    final session = host.sessions.single;
    expect(session.action, 'format');
    expect(session.source, unsaved);
    _expectBusy(tester, true);
    session.reply(_valid(formatted: output));
    await _until(
      tester,
      () => _button(tester, '格式化').onPressed != null,
      'the complete shared format output',
    );
    expect(controller.text, output);
    expect(find.text('data.json •'), findsOneWidget);
    _expectBusy(tester, false);
    await tester.tap(find.byTooltip('保存'));
    await tester.pump();
    expect(saved, [output]);
    expect(find.text('data.json •'), findsNothing);
    await _showOutput(tester);
    expect(_output(tester), _emptyOutput);
  });

  for (final fails in [false, true]) {
    testWidgets('edit then undo rejects late format ${fails ? 'error' : 'output'}', (
      tester,
    ) async {
      const original = '{"a":1}';
      await _load(tester, source: original);
      await tester.tap(find.text('格式化'));
      await tester.pump();
      final controller = _source(tester);
      controller.text = '{"a":2}';
      controller.text = original;
      final session = host.sessions.single;
      session.reply(
        fails
            ? PlatformException(code: 'internal', message: 'Old format error.')
            : _valid(formatted: '{\n  "a": 1\n}'),
      );
      await _until(
        tester,
        () => _button(tester, '格式化').onPressed != null,
        'stale format rejection',
      );
      expect(controller.text, original);
      expect(find.text('文档已更新，请重新执行'), findsOneWidget);
      expect(find.text('Old format error.'), findsNothing);
      await _showOutput(tester);
      expect(_output(tester), _emptyOutput);
      expect(host.calls, hasLength(1));
    });
  }

  testWidgets('failed shared format never logs a local validation success', (
    tester,
  ) async {
    await _load(tester);
    await tester.tap(find.text('格式化'));
    await tester.pump();
    host.sessions.single.reply({
      ..._valid(),
      'failure': 'outputTooLarge',
      'message': 'Shared formatted output exceeds its budget.',
    });
    await _until(
      tester,
      () => _button(tester, '格式化').onPressed != null,
      'the failed shared format and incremental refresh',
    );
    expect(find.text('Shared formatted output exceeds its budget.'), findsOneWidget);
    expect(_source(tester).text, '{"a":1}');
    expect(find.text('JSON 有效'), findsOneWidget);
    await _showOutput(tester);
    expect(_output(tester), _emptyOutput);
    _expectBusy(tester, false);
  });

  testWidgets('format deadline retains admission until cleanup and holds on failure', (
    tester,
  ) async {
    final testZone = Zone.current;
    final clock = tester.binding.clock;
    final formatTimers = <(Zone, Duration, Timer, DateTime)>[];
    final deadlineFiredAt = <DateTime>[];
    var formatResultSettled = false;
    Object? formatResultError;
    await _load(
      tester,
      onFormatTimerCreated: (zone, duration, timer) =>
          formatTimers.add((zone, duration, timer, clock.now())),
      onFormatTimerFired: (duration) {
        if (duration == const Duration(seconds: 5)) {
          deadlineFiredAt.add(clock.now());
        }
      },
      onFormatTaskCreated: (task) {
        unawaited(task.result.then<void>(
          (_) => formatResultSettled = true,
          onError: (Object error, StackTrace stack) {
            formatResultSettled = true;
            formatResultError = error;
          },
        ));
      },
    );
    final validate = _button(tester, '校验').onPressed!;
    final format = _button(tester, '格式化').onPressed!;
    format();
    await tester.pump();
    final deadlineTimers = formatTimers
        .where((entry) => entry.$2 == const Duration(seconds: 5))
        .toList();
    expect(deadlineTimers, hasLength(1));
    expect(deadlineTimers.single.$1.parent, same(testZone));
    final deadlineTimer = deadlineTimers.single.$3;
    final deadlineCreatedAt = deadlineTimers.single.$4;
    final session = host.sessions.single;
    String timeoutState() =>
        'bindingCreatedAt=${deadlineCreatedAt.toIso8601String()}, '
        'bindingNow=${clock.now().toIso8601String()}, '
        'bindingElapsedUs=${clock.now().difference(deadlineCreatedAt).inMicroseconds}, '
        'callbackFires=${deadlineFiredAt.length}, '
        'callbackFiredAt=${deadlineFiredAt.map((time) => time.toIso8601String()).toList()}, '
        'timerType=${deadlineTimer.runtimeType}, '
        'timerActive=${deadlineTimer.isActive}, timerTick=${deadlineTimer.tick}, '
        'resultSettled=$formatResultSettled, resultError=$formatResultError, '
        'executeSettled=${session.execution.isCompleted}, '
        'cancelReplySettled=${session.cancellation.isCompleted}, '
        'calls=${host.calls.map((call) => call.method).toList()}';
    expect(session.request['timeoutMs'], 5000);
    expect(session.execution.isCompleted, isFalse);
    expect(session.cancellation.isCompleted, isFalse);
    expect(formatResultSettled, isFalse, reason: timeoutState());
    expect(deadlineTimer.isActive, isTrue, reason: timeoutState());
    expect(deadlineTimer.tick, 0, reason: timeoutState());
    expect(deadlineFiredAt, isEmpty, reason: timeoutState());
    await tester.pump(const Duration(milliseconds: 4999));
    expect(
      clock.now().difference(deadlineCreatedAt),
      const Duration(milliseconds: 4999),
      reason: timeoutState(),
    );
    expect(session.cancelCount, 0);
    expect(formatResultSettled, isFalse, reason: timeoutState());
    expect(deadlineTimer.isActive, isTrue, reason: timeoutState());
    expect(deadlineTimer.tick, 0, reason: timeoutState());
    expect(deadlineFiredAt, isEmpty, reason: timeoutState());
    _expectBusy(tester, true);
    await tester.pump(const Duration(milliseconds: 1));
    expect(
      clock.now().difference(deadlineCreatedAt),
      const Duration(seconds: 5),
      reason: timeoutState(),
    );
    expect(deadlineFiredAt, hasLength(1), reason: timeoutState());
    expect(deadlineTimer.tick, 1, reason: timeoutState());
    expect(deadlineTimer.isActive, isFalse, reason: timeoutState());
    // Drain channel delivery at the deadline without granting more fake time.
    await _until(
      tester,
      () => session.cancelCount == 1,
      'the deadline cancellation channel request (${timeoutState()})',
      pumpDuration: Duration.zero,
    );
    expect(session.cancelCount, 1);
    _expectBusy(tester, true);
    validate();
    format();
    expect(host.sessions, hasLength(1));
    session.stop(reason: 'stop_unconfirmed');
    await _showOutput(tester);
    await _until(
      tester,
      () => _output(tester).contains('JSON worker cleanup was not confirmed.'),
      'the retained cleanup failure',
    );
    _expectBusy(tester, true);
    expect(_output(tester), isNot(contains('校验通过')));
    session.reply(_valid(formatted: '{\n  "a": 1\n}'));
    await tester.pump();
    _expectBusy(tester, true);
    expect(session.cancelCount, 1);
    expect(_source(tester).text, '{"a":1}');
    expect(host.sessions, hasLength(1));
  });

  for (final action in ['校验', '格式化']) {
    testWidgets('$action disposal waits for cancellation and observes late execute errors', (
      tester,
    ) async {
      await _load(tester);
      await tester.tap(find.text(action));
      await tester.pump();
      final session = host.sessions.single;
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pump();
      expect(session.cancelCount, 1);
      session.stop();
      await tester.pump();
      session.reply(PlatformException(code: 'internal', message: 'Late disposed result.'));
      await tester.pump();
      expect(session.cancelCount, 1);
      expect(tester.takeException(), isNull);
    });

    testWidgets('$action disposal reports unconfirmed cleanup once without stale UI', (
      tester,
    ) async {
      await _load(tester);
      await tester.tap(find.text(action));
      await tester.pump();
      final session = host.sessions.single;
      if (action == '校验') {
        // Start cleanup while mounted, then dispose before its reply arrives.
        _source(tester).text = '{"a":2}';
        await tester.pump();
      }
      final reports = <FlutterErrorDetails>[];
      final previous = FlutterError.onError;
      FlutterError.onError = (details) {
        if (details.library == 'JSON document') {
          reports.add(details);
        } else {
          previous?.call(details);
        }
      };
      addTearDown(() => FlutterError.onError = previous);
      try {
        await tester.pumpWidget(const SizedBox.shrink());
        await tester.pump();
        expect(session.cancelCount, 1);
        session.stop(reason: 'stop_unconfirmed');
        await tester.pump();
        expect(reports, hasLength(1));
        expect(reports.single.exception, isA<JsonSharedException>());
        expect(
          reports.single.exceptionAsString(),
          contains('JSON worker cleanup was not confirmed.'),
        );
        session.reply(_valid(formatted: action == '格式化' ? '{}' : null));
        await tester.pump();
        expect(reports, hasLength(1));
        expect(session.cancelCount, 1);
        expect(tester.takeException(), isNull);
      } finally {
        FlutterError.onError = previous;
      }
    });
  }

  testWidgets('incremental problems, structure navigation and key sort remain independent', (
    tester,
  ) async {
    await _load(tester, source: '{\n  "a" true\n}');
    expect(host.calls, isEmpty);
    expect(find.textContaining('缺少冒号'), findsOneWidget);
    final controller = _source(tester);
    expect(controller.problemOffset, 8);
    await tester.tap(find.textContaining('缺少冒号'));
    await tester.pump();
    expect(controller.selection.baseOffset, 8);
    const corrected = '{"z":0,"items":[{"name":"Ada"}]}';
    controller.text = corrected;
    await _until(
      tester,
      () => controller.lastValidatedSource == corrected,
      'corrected incremental diagnostics',
    );
    expect(controller.problemOffset, isNull);
    expect(host.calls, isEmpty);
    await tester.tap(find.text('结构'));
    await tester.pumpAndSettle();
    await tester.enterText(
      find.widgetWithText(TextField, '搜索 JSON Pointer 路径'),
      '/items/0/name',
    );
    await tester.pump();
    final nodeTitle = find.descendant(
      of: find.byType(ListTile),
      matching: find.text('/items/0/name'),
    );
    expect(nodeTitle, findsOneWidget);
    await tester.tap(nodeTitle);
    await tester.pump();
    expect(controller.selection.textInside(controller.text), '"Ada"');
    final sort = _button(tester, '键排序').onPressed!;
    final validate = _button(tester, '校验').onPressed!;
    sort();
    validate();
    await tester.pump();
    await _until(
      tester,
      () => _button(tester, '键排序').onPressed != null,
      'the existing isolate key-sort action',
    );
    expect(controller.text, '{\n  "items": [\n    {\n      "name": "Ada"\n    }\n  ],\n  "z": 0\n}');
    expect(host.calls, isEmpty);
    await _showOutput(tester);
    expect(_output(tester), _emptyOutput);
  });

  testWidgets('read-only mode preserves validation and disables write actions', (
    tester,
  ) async {
    var saves = 0;
    await _load(tester, readOnly: true, save: (_) async {
      saves++;
      return null;
    });
    expect(tester.widget<TextField>(find.byKey(_sourceKey)).readOnly, isTrue);
    expect(_button(tester, '格式化').onPressed, isNull);
    expect(_button(tester, '键排序').onPressed, isNull);
    final saveButton = find.byWidgetPredicate(
      (widget) => widget is IconButton && widget.tooltip == '保存',
    );
    expect(saveButton, findsOneWidget);
    expect(tester.widget<IconButton>(saveButton).onPressed, isNull);
    await _showOutput(tester);
    await tester.tap(find.text('校验'));
    await tester.pump();
    host.sessions.single.reply(_valid());
    await _until(
      tester,
      () => _button(tester, '校验').onPressed != null,
      'read-only shared validation',
    );
    expect(_output(tester), contains('校验通过'));
    expect(saves, 0);
    expect(_source(tester).text, '{"a":1}');
  });
}
