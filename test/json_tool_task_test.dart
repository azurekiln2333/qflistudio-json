import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:qfli_json/json/json_shared_execution.dart';
import 'package:qfli_json/json/json_toolchain_adapter.dart';
import 'package:qfli_json/json/json_tools.dart';
import 'package:qfli_json/json/json_workbench.dart';

const _sharedChannel = MethodChannel('qfli_json/task_test_shared_worker');

Uint8List _utf8(String value) => Uint8List.fromList(utf8.encode(value));

Map<String, Object?> _sharedSuccess({Uint8List? formattedBytes}) => {
  'valid': true,
  'failure': null,
  'message': null,
  'problems': <Object?>[],
  'formattedBytes': formattedBytes,
};

Matcher _throwsFormat(Object message) => throwsA(
  isA<FormatException>().having((error) => error.message, 'message', message),
);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;

  JsonOperationTask startShared({
    String source = '{}',
    Duration timeout = const Duration(seconds: 5),
    Duration? workerTimeout,
  }) => JsonOperationTask.withSharedFormatTaskFactory(
    JsonOperation.format,
    source,
    timeout: timeout,
    sharedFormatTaskFactory: (bytes, deadline) => JsonSharedTask.withChannel(
      action: JsonToolchainAction.format,
      sourceBytes: bytes,
      timeout: workerTimeout ?? deadline,
      channel: _sharedChannel,
    ),
  );

  tearDown(() {
    messenger.setMockMethodCallHandler(_sharedChannel, null);
  });

  test(
    'all tool defaults complete in a worker with identical results',
    () async {
      for (final operation in JsonOperation.values) {
        expect(
          await JsonOperationTask(
            operation,
            operation.initialSource,
            operation.initialSecond,
          ).result,
          operation.execute(operation.initialSource, operation.initialSecond),
          reason: operation.name,
        );
      }
    },
  );

  test('worker returns a precise validation error', () async {
    await expectLater(
      JsonOperationTask(JsonOperation.format, '{"a" true}').result,
      throwsA(
        isA<FormatException>().having(
          (e) => e.message,
          'message',
          contains('缺少冒号'),
        ),
      ),
    );
  });

  test(
    'Android format branch forwards a frozen UTF-8 snapshot and deadline',
    () async {
      final calls = <MethodCall>[];
      const input = '{"name":"林😀","ok":true}';
      const output = '{\n  "name": "林😀",\n  "ok": true\n}';
      messenger.setMockMethodCallHandler(_sharedChannel, (call) async {
        calls.add(call);
        return _sharedSuccess(formattedBytes: _utf8(output));
      });
      final factoryCalls = <(Uint8List, Duration)>[];
      final task = JsonOperationTask.withSharedFormatTaskFactory(
        JsonOperation.format,
        input,
        timeout: const Duration(seconds: 9),
        sharedFormatTaskFactory: (bytes, timeout) {
          factoryCalls.add((Uint8List.fromList(bytes), timeout));
          final sharedTask = JsonSharedTask.withChannel(
            action: JsonToolchainAction.format,
            sourceBytes: bytes,
            timeout: timeout,
            channel: _sharedChannel,
          );
          bytes.fillRange(0, bytes.length, 0);
          return sharedTask;
        },
      );

      expect(factoryCalls, hasLength(1));
      expect(factoryCalls.single.$1, orderedEquals(_utf8(input)));
      expect(factoryCalls.single.$2, const Duration(seconds: 9));
      expect(await task.result, output);
      expect(calls, hasLength(1));
      expect(calls.single.method, 'execute');
      final request = calls.single.arguments as Map;
      expect(request['action'], 'format');
      expect(request['source'], orderedEquals(_utf8(input)));
      expect(request['timeoutMs'], 9000);
      await task.cancel();
      expect(await task.result, output);
      expect(calls, hasLength(1));
    },
  );

  test('shared formatter injection leaves all other operations on isolate', () async {
    var factoryCalls = 0;
    for (final operation in JsonOperation.values) {
      if (operation == JsonOperation.format) continue;
      final output = await JsonOperationTask.withSharedFormatTaskFactory(
        operation,
        operation.initialSource,
        second: operation.initialSecond,
        sharedFormatTaskFactory: (_, _) {
          factoryCalls++;
          throw StateError('unexpected shared execution');
        },
      ).result;
      expect(
        output,
        operation.execute(operation.initialSource, operation.initialSecond),
        reason: operation.name,
      );
    }
    expect(factoryCalls, 0);
  });

  test('legacy product format preserves text above the shared UTF-8 cap', () async {
    final text = '"${'界' * 700000}"';
    var selections = 0;
    final task = JsonOperationTask.withSharedFormatTaskFactory(
      JsonOperation.format,
      text,
      usesSharedProduct: () async {
        selections++;
        return false;
      },
      sharedFormatTaskFactory: (_, _) => throw StateError('unexpected shared launch'),
    );
    expect(await task.result, text);
    expect(selections, 1);
  });

  test('an identity refusal never retries format through the local isolate', () async {
    final task = JsonOperationTask.withSharedFormatTaskFactory(
      JsonOperation.format, '{"valid":true}',
      usesSharedProduct: () async => throw const JsonSharedException(
        'abi_unsupported', 'Product ABI mismatch.',
      ),
      sharedFormatTaskFactory: (_, _) => throw StateError('unexpected shared launch'),
    );
    await expectLater(task.result, _throwsFormat('Product ABI mismatch.'));
  });

  for (final shared in [false, true]) {
    test('cancel before route reply prevents format launch (shared=$shared)', () async {
      final route = Completer<bool>();
      var starts = 0;
      final task = JsonOperationTask.withSharedFormatTaskFactory(
        JsonOperation.format, '{}',
        usesSharedProduct: () => route.future,
        sharedFormatTaskFactory: (_, _) {
          starts++;
          throw StateError('unexpected shared launch');
        },
      );
      final cancelled = expectLater(task.result, _throwsFormat('操作已取消'));
      await task.cancel();
      await cancelled;
      route.complete(shared);
      await Future<void>.value();
      expect(starts, 0);
    });
  }

  test('shared format reports parser diagnostics without a local fallback', () async {
    messenger.setMockMethodCallHandler(_sharedChannel, (_) async => {
      ..._sharedSuccess(),
      'valid': false,
      'failure': 'invalidJson',
      'message': 'Missing colon.',
      'problems': [
        {
          'message': 'Missing colon.',
          'startOffset': 8,
          'endOffset': 9,
          'line': 2,
          'column': 7,
        },
      ],
    });
    await expectLater(
      startShared(source: '{\n  "a" true\n}').result,
      _throwsFormat('2:7: Missing colon.'),
    );
  });

  test('shared format reports semantic failure without fabricated output', () async {
    messenger.setMockMethodCallHandler(_sharedChannel, (_) async => {
      ..._sharedSuccess(),
      'failure': 'outputTooLarge',
      'message': 'The formatted document exceeds the output budget.',
    });
    await expectLater(
      startShared().result,
      _throwsFormat('The formatted document exceeds the output budget.'),
    );
  });

  test('shared format rejects a malformed success instead of falling back', () async {
    messenger.setMockMethodCallHandler(
      _sharedChannel,
      (_) async => _sharedSuccess(),
    );
    await expectLater(
      startShared().result,
      _throwsFormat('The shared JSON worker returned invalid data.'),
    );
  });

  for (final failure in [
    (
      'missing backend',
      MissingPluginException(),
      'The shared JSON worker is not installed.',
    ),
    (
      'native error',
      PlatformException(code: 'internal', message: 'Native formatting failed.'),
      'Native formatting failed.',
    ),
  ]) {
    test('shared format surfaces ${failure.$1} without a local fallback', () async {
      messenger.setMockMethodCallHandler(
        _sharedChannel,
        (_) async => throw failure.$2,
      );
      await expectLater(startShared().result, _throwsFormat(failure.$3));
    });
  }

  for (final failure in [
    (const FormatException('Shared formatter could not start.'),
      'Shared formatter could not start.'),
    (StateError('private failure'), '操作未能完成，请检查输入数据'),
  ]) {
    test('shared formatter startup reports ${failure.$2}', () async {
      final task = JsonOperationTask.withSharedFormatTaskFactory(
        JsonOperation.format,
        '{}',
        sharedFormatTaskFactory: (_, _) => throw failure.$1,
      );
      await expectLater(task.result, _throwsFormat(failure.$2));
    });
  }

  test('shared format checks both text limits before creating a worker', () async {
    final oversized = 'a' * (JsonWorkbench.maximumLength + 1);
    var factoryCalls = 0;
    for (final input in [(oversized, ''), ('{}', oversized)]) {
      final task = JsonOperationTask.withSharedFormatTaskFactory(
        JsonOperation.format,
        input.$1,
        second: input.$2,
        sharedFormatTaskFactory: (_, _) {
          factoryCalls++;
          throw StateError('oversized input reached the worker');
        },
      );
      await expectLater(task.result, _throwsFormat('输入超过 2 Mi 字符上限'));
    }
    expect(factoryCalls, 0);
  });

  test('shared UTF-8 byte admission remains distinct from the text limit', () async {
    var calls = 0;
    messenger.setMockMethodCallHandler(_sharedChannel, (_) async {
      calls++;
      return _sharedSuccess(formattedBytes: _utf8('{}'));
    });
    final source = jsonEncode('林' * (JsonToolchainAdapter.maximumInputBytes ~/ 3 + 1));
    expect(source.length, lessThan(JsonWorkbench.maximumLength));
    await expectLater(
      startShared(source: source).result,
      _throwsFormat('Input exceeds the 2 MiB UTF-8 byte limit.'),
    );
    expect(calls, 0);
  });

  test('shared format enforces the existing tool output character limit', () async {
    messenger.setMockMethodCallHandler(_sharedChannel, (_) async =>
      _sharedSuccess(
        formattedBytes: _utf8(jsonEncode('a' * JsonWorkbench.maximumOutputLength)),
      ),
    );
    await expectLater(
      startShared().result,
      _throwsFormat('结果超过 4 Mi 字符上限，请缩小输入'),
    );
  });

  testWidgets(
    'shared cancellation waits for cleanup across timeout and rejects late success',
    (tester) async {
      final execution = Completer<Object?>();
      final cancellation = Completer<Object?>();
      final calls = <MethodCall>[];
      messenger.setMockMethodCallHandler(_sharedChannel, (call) {
        calls.add(call);
        return call.method == 'execute' ? execution.future : cancellation.future;
      });
      final task = startShared(
        timeout: const Duration(milliseconds: 20),
        workerTimeout: const Duration(seconds: 5),
      );
      var resultSettled = false;
      final result = expectLater(
        task.result.whenComplete(() => resultSettled = true),
        _throwsFormat('操作已取消'),
      );
      final cancel = task.cancel();
      expect(identical(cancel, task.cancel()), isTrue);
      var cancelled = false;
      final observed = cancel.then((_) => cancelled = true);
      await tester.pump(const Duration(milliseconds: 20));
      // A deadline cannot replace an already requested cancellation.
      expect(identical(cancel, task.cancel()), isTrue);
      expect(calls.map((call) => call.method), ['execute', 'cancel']);
      expect(calls.last.arguments, {'id': (calls.first.arguments as Map)['id']});
      expect(cancelled, isFalse);
      expect(resultSettled, isFalse);
      execution.complete(_sharedSuccess(formattedBytes: _utf8('{}')));
      await tester.pump();
      expect(cancelled, isFalse);
      expect(resultSettled, isFalse);
      cancellation.complete({'confirmedStop': true, 'reason': 'cancelled'});
      await tester.pump();
      await observed;
      await result;
      expect(cancelled, isTrue);
      await task.cancel();
      expect(calls, hasLength(2));
      await expectLater(task.result, _throwsFormat('操作已取消'));
    },
  );

  test(
    'shared cancellation cleanup failure is returned and rejects late success',
    () async {
      final execution = Completer<Object?>();
      messenger.setMockMethodCallHandler(_sharedChannel, (call) async {
        if (call.method == 'execute') return execution.future;
        return {'confirmedStop': false, 'reason': 'stop_unconfirmed'};
      });
      final task = startShared();
      const message = 'JSON worker cleanup was not confirmed.';
      final cleanupFailure = throwsA(isA<JsonSharedException>().having(
        (error) => error.code,
        'code',
        'stop_unconfirmed',
      ));
      final result = expectLater(task.result, _throwsFormat(message));
      final cancel = task.cancel();
      await expectLater(cancel, cleanupFailure);
      await result;
      expect(identical(cancel, task.cancel()), isTrue);
      await expectLater(task.cancel(), cleanupFailure);
      execution.complete(_sharedSuccess(formattedBytes: _utf8('{}')));
      await Future<void>.delayed(Duration.zero);
      await expectLater(task.result, _throwsFormat(message));
    },
  );

  testWidgets(
    'timeout waits for shared cleanup and keeps its reason on explicit cancel',
    (tester) async {
      final execution = Completer<Object?>();
      final cancellation = Completer<Object?>();
      final calls = <String>[];
      messenger.setMockMethodCallHandler(_sharedChannel, (call) {
        calls.add(call.method);
        return call.method == 'execute' ? execution.future : cancellation.future;
      });
      final task = startShared(
        timeout: const Duration(milliseconds: 20),
        workerTimeout: const Duration(seconds: 5),
      );
      var resultSettled = false;
      final result = expectLater(
        task.result.whenComplete(() => resultSettled = true),
        _throwsFormat('处理超时，请缩小输入或简化 Schema 规则'),
      );
      await tester.pump(const Duration(milliseconds: 20));
      expect(calls, ['execute', 'cancel']);
      expect(resultSettled, isFalse);
      final cancel = task.cancel();
      expect(identical(cancel, task.cancel()), isTrue);
      cancellation.complete({'confirmedStop': true, 'reason': 'cancelled'});
      await tester.pump();
      await cancel;
      await result;
      execution.complete(_sharedSuccess(formattedBytes: _utf8('{}')));
      await tester.pump();
      await expectLater(
        task.result,
        _throwsFormat('处理超时，请缩小输入或简化 Schema 规则'),
      );
    },
  );

  testWidgets('timeout cleanup errors remain visible to an explicit cancel', (tester) async {
    final execution = Completer<Object?>();
    final cancellation = Completer<Object?>();
    messenger.setMockMethodCallHandler(_sharedChannel, (call) =>
      call.method == 'execute' ? execution.future : cancellation.future,
    );
    final task = startShared(
      timeout: const Duration(milliseconds: 20),
      workerTimeout: const Duration(seconds: 5),
    );
    const message = 'JSON worker cleanup was not confirmed.';
    final cleanupFailure = throwsA(isA<JsonSharedException>().having(
      (error) => error.code,
      'code',
      'stop_unconfirmed',
    ));
    final result = expectLater(task.result, _throwsFormat(message));
    await tester.pump(const Duration(milliseconds: 20));
    final cancel = task.cancel();
    final cancelled = expectLater(cancel, cleanupFailure);
    cancellation.complete({'confirmedStop': false, 'reason': 'stop_unconfirmed'});
    await tester.pump();
    await cancelled;
    await result;
    expect(identical(cancel, task.cancel()), isTrue);
    await expectLater(task.cancel(), cleanupFailure);
    execution.complete(_sharedSuccess(formattedBytes: _utf8('{}')));
    await tester.pump();
    await expectLater(task.result, _throwsFormat(message));
  });

  test(
    'a pathological pattern times out without blocking the caller',
    () async {
      final task = JsonOperationTask(
        JsonOperation.schema,
        jsonEncode('${'a' * 100}!'),
        r'{"pattern":"^(a+)+$"}',
        const Duration(milliseconds: 200),
      );
      await expectLater(
        task.result,
        throwsA(
          isA<FormatException>().having(
            (e) => e.message,
            'message',
            contains('超时'),
          ),
        ),
      );
      expect(
        await JsonOperationTask(JsonOperation.minify, '{ "ok": true }').result,
        '{"ok":true}',
      );
    },
  );

  test('cancellation also works before worker creation completes', () async {
    final task = JsonOperationTask(JsonOperation.format, '{}');
    final result = expectLater(
      task.result,
      throwsA(
        isA<FormatException>().having(
          (e) => e.message,
          'message',
          contains('取消'),
        ),
      ),
    );
    await task.cancel();
    await task.cancel();
    await result;
  });

  test('raw text escaping follows the same input limit as JSON tools', () {
    expect(
      () =>
          JsonOperation.quote.execute('a' * (JsonWorkbench.maximumLength + 1)),
      throwsFormatException,
    );
  });
}
