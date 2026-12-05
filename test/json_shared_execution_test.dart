import 'dart:async';
import 'dart:convert';
import 'dart:ffi' show Abi;
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:qfli_json/json/json_shared_execution.dart';
import 'package:qfli_json/json/json_toolchain_adapter.dart';

const _channel = MethodChannel('qfli_json/shared_worker');

// StandardMethodCodec encodes strings as UTF-8, replacing isolated UTF-16
// surrogates before the decoder sees them. Supply those two decoder fixtures
// directly; lifecycle tests below use the real mock binary messenger.
class _DirectReplyChannel extends MethodChannel {
  const _DirectReplyChannel(this.reply) : super('qfli_json/test_direct_reply');

  final Object? reply;

  @override
  Future<T?> invokeMethod<T>(String method, [dynamic arguments]) async =>
      reply as T?;
}

Uint8List _bytes(String value) => Uint8List.fromList(utf8.encode(value));

Map<String, Object?> _valid({Uint8List? formattedBytes}) => {
  'valid': true,
  'failure': null,
  'message': null,
  'problems': <Object?>[],
  'formattedBytes': formattedBytes,
};

Map<String, Object?> _problem() => {
  'message': 'Expected a value.',
  'startOffset': 2,
  'endOffset': 3,
  'line': 1,
  'column': 3,
};

Map<String, Object?> _invalidJson() => {
  'valid': false,
  'failure': 'invalidJson',
  'message': 'Expected a value.',
  'problems': <Object?>[_problem()],
  'formattedBytes': null,
};

Matcher _error(String code) => isA<JsonSharedException>().having(
  (error) => error.code,
  'code',
  code,
);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;

  void host(Future<Object?> Function(MethodCall)? handler) {
    messenger.setMockMethodCallHandler(_channel, handler);
  }

  JsonSharedTask start({
    JsonToolchainAction action = JsonToolchainAction.validate,
    Uint8List? source,
    Duration timeout = const Duration(seconds: 5),
  }) => JsonSharedTask.withChannel(
    action: action,
    sourceBytes: source ?? _bytes('{}'),
    timeout: timeout,
    channel: _channel,
  );

  tearDown(() {
    host(null);
    debugDefaultTargetPlatformOverride = null;
  });

  test('execute sends a fresh exact request and captures source bytes', () async {
    final calls = <MethodCall>[];
    host((call) async {
      calls.add(call);
      return _valid();
    });
    final source = _bytes('{"name":"林😀"}');
    final original = Uint8List.fromList(source);
    final task = start(source: source, timeout: const Duration(seconds: 7));
    source.fillRange(0, source.length, 0);
    expect((await task.result).succeeded, isTrue);
    expect(calls, hasLength(1));
    expect(calls.single.method, 'execute');
    final request = calls.single.arguments as Map;
    expect(request.keys, unorderedEquals(['id', 'action', 'source', 'timeoutMs']));
    expect(request['id'], matches(RegExp(r'^[0-9a-f]{32}$')));
    expect(request['action'], 'validate');
    expect(request['source'], isA<Uint8List>());
    expect(request['source'], orderedEquals(original));
    expect(request['timeoutMs'], 7000);
    await start().result;
    expect((calls.last.arguments as Map)['id'], isNot(request['id']));
  });

  test('format returns complete immutable UTF-8 output', () async {
    const document = '{\n  "name": "林😀",\n  "value": null\n}';
    host((call) async {
      expect((call.arguments as Map)['action'], 'format');
      return _valid(formattedBytes: _bytes(document));
    });
    final result = await start(action: JsonToolchainAction.format).result;
    expect(result.valid, isTrue);
    expect(result.succeeded, isTrue);
    expect(result.failure, isNull);
    expect(result.formattedText, document);
    expect(result.formattedBytes, orderedEquals(utf8.encode(document)));
    expect(() => result.formattedBytes![0] = 0, throwsUnsupportedError);
    expect(() => result.formattedBytes!.add(0), throwsUnsupportedError);
    expect(() => result.problems.clear(), throwsUnsupportedError);
  });

  test('invalid JSON remains a semantic result with immutable diagnostics', () async {
    host((_) async => _invalidJson());
    final result = await start(source: _bytes('[ ? ]')).result;
    expect(result.valid, isFalse);
    expect(result.succeeded, isFalse);
    expect(result.failure, JsonToolchainFailure.invalidJson);
    expect(result.message, 'Expected a value.');
    expect(result.formattedBytes, isNull);
    expect(result.diagnosticText, '1:3: Expected a value.');
    final problem = result.problems.single;
    expect(problem.startOffset, 2);
    expect(problem.endOffset, 3);
    expect(problem.line, 1);
    expect(problem.column, 3);
    expect(() => result.problems.clear(), throwsUnsupportedError);
    expect(() => result.formattedText, throwsA(_error('invalidJson')));
  });

  test('UTF-16 and EOF diagnostic ranges survive the channel unchanged', () async {
    host((_) async => {
      ..._invalidJson(),
      'problems': [
        {
          ..._problem(),
          'message': 'After a surrogate pair.',
          'startOffset': 7,
          'endOffset': 8,
          'line': 2,
          'column': 3,
        },
        {
          ..._problem(),
          'message': 'Unexpected EOF.',
          'startOffset': 8,
          'endOffset': 8,
          'line': 2,
          'column': 4,
        },
      ],
    });
    final result = await start(source: _bytes('["😀",\r\n')).result;
    expect(result.problems.map((p) => p.startOffset), [7, 8]);
    expect(result.problems.map((p) => p.endOffset), [8, 8]);
    expect(result.problems.map((p) => p.line), [2, 2]);
    expect(result.problems.map((p) => p.column), [3, 4]);
  });

  test('decoded NUL remains valid semantic diagnostic text', () async {
    const message = 'Duplicate key "\u0000".';
    host((_) async => {
      ..._invalidJson(),
      'message': message,
      'problems': [{..._problem(), 'message': message}],
    });
    final result = await start().result;
    expect(result.message, message);
    expect(result.problems.single.message, message);
  });

  for (final entry in [
    (JsonToolchainFailure.invalidUtf8, null),
    (JsonToolchainFailure.inputTooLarge, null),
    (JsonToolchainFailure.outputTooLarge, true),
  ]) {
    test('${entry.$1.name} preserves actual validity without artifact bytes', () async {
      host((_) async => {
        'valid': entry.$2,
        'failure': entry.$1.name,
        'message': 'The operation exceeded its admitted input or output.',
        'problems': <Object?>[],
        'formattedBytes': null,
      });
      final result = await start(
        action: JsonToolchainAction.format,
        source: Uint8List.fromList([0xff]),
      ).result;
      expect(result.failure, entry.$1);
      expect(result.valid, entry.$2);
      expect(result.succeeded, isFalse);
      expect(result.problems, isEmpty);
      expect(result.formattedBytes, isNull);
      expect(() => result.formattedText, throwsA(_error(entry.$1.name)));
    });
  }

  test('source and deadline admission reject before a native call', () async {
    var calls = 0;
    host((_) async {
      calls++;
      return _valid();
    });
    expect(
      () => start(source: Uint8List(2 * 1024 * 1024 + 1)),
      throwsA(_error('payload_too_large')),
    );
    for (final milliseconds in [-1, 0, 999, 120001]) {
      expect(
        () => start(timeout: Duration(milliseconds: milliseconds)),
        throwsA(_error('bad_request')),
      );
    }
    expect(calls, 0);
    await start(source: Uint8List(2 * 1024 * 1024)).result;
    await start(timeout: const Duration(seconds: 1)).result;
    await start(timeout: const Duration(seconds: 120)).result;
    expect(calls, 3);
  });

  test('missing native backend never falls back to a local parser', () async {
    host(null);
    await expectLater(
      start(source: _bytes('{"valid":true}')).result,
      throwsA(_error('toolchain_unavailable')),
    );
  });

  for (final code in ['busy', 'timeout', 'internal', 'toolchain_unavailable']) {
    test('native $code remains an execution error', () async {
      host((_) async => throw PlatformException(code: code, message: 'Native failure.'));
      await expectLater(start().result, throwsA(_error(code)));
    });
  }

  test('production platform detection ignores the UI test override', () {
    debugDefaultTargetPlatformOverride = TargetPlatform.android;
    expect(JsonSharedExecution.isSupportedPlatform, Platform.isAndroid);
    if (!Platform.isAndroid) {
      expect(
        () => JsonSharedExecution.start(
          action: JsonToolchainAction.validate,
          sourceBytes: _bytes('{}'),
        ),
        throwsA(_error('toolchain_unavailable')),
      );
    }
  });

  test('resolveProductRoute sends only the actual process ABI', () async {
    final calls = <MethodCall>[];
    String route = 'legacy-product';
    host((call) async {
      calls.add(call);
      return route;
    });
    for (final (abi, name) in [
      (Abi.androidArm, 'armeabi-v7a'),
      (Abi.androidArm64, 'arm64-v8a'),
      (Abi.androidX64, 'x86_64'),
    ]) {
      expect(await JsonSharedExecution.resolveAndroidProductRoute(abi), isFalse);
      expect(calls.last.method, 'resolveProductRoute');
      expect(calls.last.arguments, {'processAbi': name});
    }
    route = 'shared-product';
    expect(await JsonSharedExecution.resolveAndroidProductRoute(Abi.androidX64), isTrue);
    await expectLater(
      JsonSharedExecution.resolveAndroidProductRoute(Abi.androidIA32),
      throwsA(_error('abi_unsupported')),
    );
    expect(calls, hasLength(4));
  });

  test('route lookup errors cannot select app-local execution', () async {
    Future<bool> resolve() => JsonSharedExecution.resolveAndroidProductRoute(Abi.androidArm64);
    for (final invalid in [null, true, '', 'legacy', {'route': 'legacy-product'}]) {
      host((_) async => invalid);
      await expectLater(resolve(), throwsA(_error('protocol_error')));
    }
    host((_) async => throw PlatformException(code: 'abi_unsupported'));
    await expectLater(resolve(), throwsA(_error('abi_unsupported')));
    host(null);
    await expectLater(resolve(), throwsA(_error('toolchain_unavailable')));
  });

  for (final lateRoute in ['legacy-product', 'shared-product']) {
    testWidgets('route lookup times out before a late $lateRoute response', (tester) async {
      final reply = Completer<Object?>();
      final calls = <MethodCall>[];
      host((call) {
        calls.add(call);
        return reply.future;
      });
      final route = JsonSharedExecution.resolveAndroidProductRoute(Abi.androidArm64);
      var settled = false;
      unawaited(route.then(
        (_) => settled = true,
        onError: (Object _) => settled = true,
      ));
      final failure = expectLater(route, throwsA(_error('timeout')));
      await tester.pump(const Duration(milliseconds: 4999));
      expect(settled, isFalse);
      await tester.pump(const Duration(milliseconds: 1));
      await failure;
      expect(settled, isTrue);
      reply.complete(lateRoute);
      await tester.pump();
      expect(calls.map((call) => call.method), ['resolveProductRoute']);
    });
  }

  test('cancel follows execute and waits for the host cleanup reply', () async {
    final execution = Completer<Object?>();
    final cancellation = Completer<Object?>();
    final cancelSeen = Completer<void>();
    final calls = <MethodCall>[];
    host((call) {
      calls.add(call);
      if (call.method == 'execute') return execution.future;
      cancelSeen.complete();
      return cancellation.future;
    });
    final task = start();
    final result = expectLater(task.result, throwsA(_error('cancelled')));
    final first = task.cancel();
    final second = task.cancel();
    expect(identical(first, second), isTrue);
    var stopped = false;
    final observed = first.then((_) => stopped = true);
    await cancelSeen.future;
    expect(calls.map((call) => call.method), ['execute', 'cancel']);
    expect(
      calls.last.arguments,
      {'id': (calls.first.arguments as Map)['id']},
    );
    expect(stopped, isFalse);
    cancellation.complete({'confirmedStop': true, 'reason': 'cancelled'});
    await observed;
    await result;
    expect(stopped, isTrue);
    // An already queued response cannot revive a cancelled operation.
    execution.complete(_valid());
    await Future<void>.value();
    await expectLater(task.result, throwsA(_error('cancelled')));
    await task.cancel();
    expect(calls, hasLength(2));
  });

  test('natural completion racing cancel needs the original execute reply', () async {
    final execution = Completer<Object?>();
    final cancelSeen = Completer<void>();
    host((call) {
      if (call.method == 'execute') return execution.future;
      cancelSeen.complete();
      return Future.value({'confirmedStop': false, 'reason': 'session_not_active'});
    });
    final task = start();
    final result = expectLater(task.result, throwsA(_error('cancelled')));
    var stopped = false;
    final cancel = task.cancel().then((_) => stopped = true);
    await cancelSeen.future;
    await Future<void>.value();
    expect(stopped, isFalse);
    execution.complete(_valid());
    await cancel;
    await result;
    expect(stopped, isTrue);
  });

  test('cancel after delivered completion does not send another native request', () async {
    final calls = <String>[];
    host((call) async {
      calls.add(call.method);
      return _valid();
    });
    final task = start();
    final result = await task.result;
    await task.cancel();
    expect(identical(await task.result, result), isTrue);
    expect(calls, ['execute']);
  });

  test('an unconfirmed active stop fails both handles and ignores late success', () async {
    final execution = Completer<Object?>();
    host((call) {
      if (call.method == 'execute') return execution.future;
      return Future.value({'confirmedStop': false, 'reason': 'stop_unconfirmed'});
    });
    final task = start();
    final result = expectLater(task.result, throwsA(_error('stop_unconfirmed')));
    await expectLater(task.cancel(), throwsA(_error('stop_unconfirmed')));
    await result;
    execution.complete(_valid());
    await Future<void>.value();
    await expectLater(task.result, throwsA(_error('stop_unconfirmed')));
    await expectLater(task.cancel(), throwsA(_error('stop_unconfirmed')));
  });

  test('session-not-active cannot prove cleanup after an unconfirmed native exit', () async {
    final execution = Completer<Object?>();
    host((call) {
      if (call.method == 'execute') return execution.future;
      execution.completeError(PlatformException(code: 'stop_unconfirmed'));
      return Future.value({'confirmedStop': false, 'reason': 'session_not_active'});
    });
    final task = start();
    final result = expectLater(task.result, throwsA(_error('stop_unconfirmed')));
    await expectLater(task.cancel(), throwsA(_error('stop_unconfirmed')));
    await result;
  });

  test('cancel after an unconfirmed execution result still fails cleanup', () async {
    host((_) async => throw PlatformException(code: 'stop_unconfirmed'));
    final task = start();
    await expectLater(task.result, throwsA(_error('stop_unconfirmed')));
    await expectLater(task.cancel(), throwsA(_error('stop_unconfirmed')));
  });

  final badCancellationReplies = <String, Object?>{
    'missing confirmation': {'reason': 'cancelled'},
    'extra key': {'confirmedStop': true, 'reason': 'cancelled', 'extra': 1},
    'string boolean': {'confirmedStop': 'true', 'reason': 'cancelled'},
    'unknown reason': {'confirmedStop': true, 'reason': 'finished'},
    'contradictory confirmation': {'confirmedStop': true, 'reason': 'stop_unconfirmed'},
    'false cancelled': {'confirmedStop': false, 'reason': 'cancelled'},
  };
  for (final entry in badCancellationReplies.entries) {
    test('reject cancel reply with ${entry.key}', () async {
      final execution = Completer<Object?>();
      host((call) => call.method == 'execute'
          ? execution.future
          : Future.value(entry.value));
      final task = start();
      final result = expectLater(task.result, throwsA(_error('protocol_error')));
      await expectLater(task.cancel(), throwsA(_error('protocol_error')));
      await result;
      execution.complete(_valid());
      await Future<void>.value();
    });
  }

  final badResults = <String, Object? Function()>{
    'null': () => null,
    'extra key': () => {..._valid(), 'exitCode': 0},
    'missing key': () => _valid()..remove('formattedBytes'),
    'wrong validity type': () => {..._valid(), 'valid': 1},
    'unknown failure': () => {..._valid(), 'failure': 'unknown'},
    'invalidJson with true validity': () => {..._invalidJson(), 'valid': true},
    'success with false validity': () => {..._valid(), 'valid': false},
    'success with a message': () => {..._valid(), 'message': 'Unexpected'},
    'failure with no message': () => {..._invalidJson(), 'message': null},
    'failure with empty message': () => {..._invalidJson(), 'message': ''},
    'missing parser diagnostics': () => {..._invalidJson(), 'problems': <Object?>[]},
    'success with parser diagnostics': () => {..._valid(), 'problems': [_problem()]},
    'non-list diagnostics': () => {..._invalidJson(), 'problems': {}},
    'artifact on validate': () => _valid(formattedBytes: _bytes('{}')),
    'oversized semantic message': () => {..._invalidJson(), 'message': '林' * 22000},
    'output limit on validate': () => {
      ..._valid(), 'failure': 'outputTooLarge', 'message': 'Output too large.',
    },
  };
  for (final entry in badResults.entries) {
    test('reject response with ${entry.key}', () async {
      host((_) async => entry.value());
      await expectLater(start().result, throwsA(_error('protocol_error')));
    });
  }

  final badProblems = <String, Map<String, Object?> Function()>{
    'extra key': () => {..._problem(), 'file': 'source.json'},
    'missing column': () => _problem()..remove('column'),
    'wrong message type': () => {..._problem(), 'message': 3},
    'negative offset': () => {..._problem(), 'startOffset': -1},
    'reversed range': () => {..._problem(), 'endOffset': 1},
    'multiple code units': () => {..._problem(), 'endOffset': 4},
    'fractional offset': () => {..._problem(), 'startOffset': 2.0},
    'zero line': () => {..._problem(), 'line': 0},
    'zero column': () => {..._problem(), 'column': 0},
    'oversized column': () => {..._problem(), 'column': 2 * 1024 * 1024 + 2},
  };
  for (final entry in badProblems.entries) {
    test('reject diagnostic with ${entry.key}', () async {
      host((_) async => {..._invalidJson(), 'problems': [entry.value()]});
      await expectLater(start().result, throwsA(_error('protocol_error')));
    });
  }

  for (final location in ['message', 'problem']) {
    test('reject isolated surrogate in $location before result creation', () async {
      final reply = location == 'message'
          ? {..._invalidJson(), 'message': '\ud800'}
          : {..._invalidJson(), 'problems': [{..._problem(), 'message': '\udfff'}]};
      final task = JsonSharedTask.withChannel(
        action: JsonToolchainAction.validate,
        sourceBytes: _bytes('{}'),
        channel: _DirectReplyChannel(reply),
      );
      await expectLater(task.result, throwsA(_error('protocol_error')));
    });
  }

  test('escaped diagnostic bytes count toward the semantic response budget', () async {
    // Each control character becomes six JSON bytes. Counting only Dart
    // characters or the unescaped UTF-8 string would admit this response.
    host((_) async => {
      ..._invalidJson(),
      'message': '\u0001' * 11000,
    });
    await expectLater(start().result, throwsA(_error('protocol_error')));
  });

  final badFormattedBytes = <String, Object? Function()>{
    'missing': () => null,
    'empty': () => Uint8List(0),
    'wrong byte container': () => <int>[123, 125],
    'malformed UTF-8': () => Uint8List.fromList([0xc0, 0xaf]),
    'truncated UTF-8': () => Uint8List.fromList([0xf0, 0x9f, 0x98]),
    'oversized': () => Uint8List(12 * 1024 * 1024 + 1),
  };
  for (final entry in badFormattedBytes.entries) {
    test('reject ${entry.key} formatted artifact', () async {
      host((_) async => {..._valid(), 'formattedBytes': entry.value()});
      await expectLater(
        start(action: JsonToolchainAction.format).result,
        throwsA(_error('protocol_error')),
      );
    });
  }

  test('failed format cannot carry partial formatted bytes', () async {
    host((_) async => {..._invalidJson(), 'formattedBytes': _bytes('{')});
    await expectLater(
      start(action: JsonToolchainAction.format).result,
      throwsA(_error('protocol_error')),
    );
  });
}
