import 'dart:async';
import 'dart:convert';
import 'dart:ffi' show Abi;
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:path/path.dart' as p;
import 'package:qfli_json/json/json_runner.dart';
import 'package:qfli_json/json/json_shared_execution.dart';
import 'package:qfli_json/json/json_toolchain_adapter.dart';
import 'package:qfli_studio_core/terminal/shell/sandbox_shell_backend.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late Directory project;
  setUp(() {
    project = Directory.systemTemp.createTempSync('json_runner_');
  });
  tearDown(() async {
    await project.delete(recursive: true);
  });
  Future<File> write(String name, String source) =>
      File(p.join(project.path, name)).writeAsString(source);
  test(
    'valid JSON runs through the product runner and prints real formatted output',
    () async {
      final file = await write('data.json', '{"a":[true,null]}');
      final result = (await const JsonRunner().run(
        projectPath: project.path,
        entryFile: file.path,
      ))!;
      expect(await result.exitCode, 0);
      expect(
        await result.stdout.join('\n'),
        '{\n  "a": [\n    true,\n    null\n  ]\n}',
      );
      expect(await result.stderr.toList(), isEmpty);
    },
  );
  test(
    'invalid data fails with exact diagnostic; missing file is not-run status',
    () async {
      final file = await write('data.json', '{\n"a" true}');
      final result = (await const JsonRunner().run(
        projectPath: project.path,
        entryFile: file.path,
      ))!;
      expect(await result.exitCode, 1);
      expect(await result.stdout.toList(), isEmpty);
      expect(await result.stderr.join(), contains('第 2 行'));
      final missing = (await const JsonRunner().run(
        projectPath: project.path,
        entryFile: p.join(project.path, 'absent.json'),
      ))!;
      expect(await missing.exitCode, 127);
      expect(
        await const JsonRunner().run(
          projectPath: project.path,
          entryFile: 'other.py',
        ),
        isNull,
      );
    },
  );
  test('terminal parses quoted paths and never overwrites the input', () async {
    final file = await write('my data.json', '{"a/b":[null,2]}');
    final backend = SandboxShellBackend(
      sandboxRoot: project.path,
      delegate: jsonTerminalCommand,
    );
    final chunks = <String>[];
    final subscription = backend.output.listen((c) => chunks.add(c.text));
    await backend.execute('json get "my data.json" /a~1b/0');
    expect(backend.lastExitCode, 0);
    expect(chunks.join(), contains('null'));
    chunks.clear();
    await backend.execute('json get "my data.json" /missing');
    expect(backend.lastExitCode, 1);
    expect(chunks.join(), contains('路径不存在'));
    await backend.execute('json format "my data.json"');
    expect(await file.readAsString(), '{"a/b":[null,2]}');
    chunks.clear();
    await backend.execute('json check ../outside.json');
    expect(backend.lastExitCode, 1);
    expect(chunks.join(), contains('不能越出沙盒'));
    await subscription.cancel();
    await backend.shutdown();
  });
  test(
    'valid UTF-8 with excessive formatted output reports the output limit',
    () async {
      final source =
          '${'[' * 100}[${List.filled(15000, '"${'x' * 100}"').join(',')}]${']' * 100}';
      final file = await write('data.json', source);
      final result = (await const JsonRunner().run(
        projectPath: project.path,
        entryFile: file.path,
      ))!;
      expect(await result.exitCode, 1);
      final error = await result.stderr.join();
      expect(error, contains('结果超过'));
      expect(error, isNot(contains('有效 UTF-8')));
      expect(await result.stdout.toList(), isEmpty);
      expect(await file.readAsString(), source);
    },
  );
  test(
    'oversized and non-UTF8 inputs fail without successful output',
    () async {
      final file = await write('data.json', ' ' * (2 * 1024 * 1024 + 1));
      expect(
        await (await const JsonRunner().run(
          projectPath: project.path,
          entryFile: file.path,
        ))!.exitCode,
        1,
      );
      await file.writeAsBytes([0xff, 0xfe]);
      expect(
        await (await const JsonRunner().run(
          projectPath: project.path,
          entryFile: file.path,
        ))!.exitCode,
        1,
      );
    },
  );

  group('shared Android execution route', () {
    const channel = MethodChannel('qfli_json/test_runner_shared_worker');
    final messenger =
        TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;

    JsonSharedTask startShared({
      required JsonToolchainAction action,
      required Uint8List sourceBytes,
    }) => JsonSharedTask.withChannel(
      action: action,
      sourceBytes: sourceBytes,
      channel: channel,
    );

    JsonRunner runner() => JsonRunner.withSharedExecution(startShared);

    Map<String, Object?> valid([String? formatted]) => {
      'valid': true,
      'failure': null,
      'message': null,
      'problems': <Object?>[],
      'formattedBytes': formatted == null
          ? null
          : Uint8List.fromList(utf8.encode(formatted)),
    };

    Map<String, Object?> invalidJson() => {
      'valid': false,
      'failure': 'invalidJson',
      'message': 'Worker rejected the value.',
      'problems': <Object?>[
        {
          'message': 'Worker rejected the value.',
          'startOffset': 2,
          'endOffset': 3,
          'line': 2,
          'column': 1,
        },
      ],
      'formattedBytes': null,
    };

    SandboxShellBackend terminal(
      List<String> chunks, {
      Future<bool> Function()? usesSharedProduct,
    }) {
      final backend = SandboxShellBackend(
        sandboxRoot: project.path,
        delegate: (backend, command) => jsonTerminalCommandWithSharedExecution(
          backend,
          command,
          startShared: startShared,
          usesSharedProduct: usesSharedProduct,
        ),
      );
      final subscription = backend.output.listen((chunk) {
        chunks.add(chunk.text);
      });
      addTearDown(() async {
        await subscription.cancel();
        await backend.shutdown();
      });
      return backend;
    }

    tearDown(() {
      messenger.setMockMethodCallHandler(channel, null);
    });

    test('Run and terminal check/format choose legacy before executing', () async {
      final file = await write('data.json', '{"x":1}');
      var selections = 0;
      Future<bool> legacy() async {
        selections++;
        return false;
      }
      final calls = <MethodCall>[];
      messenger.setMockMethodCallHandler(channel, (call) async {
        calls.add(call);
        throw PlatformException(code: 'internal');
      });
      final run = (await JsonRunner.withSharedExecution(
        startShared, usesSharedProduct: legacy,
      ).run(projectPath: project.path, entryFile: file.path))!;
      expect(await run.exitCode, 0);
      expect(await run.stdout.join('\n'), '{\n  "x": 1\n}');
      final chunks = <String>[];
      final backend = terminal(chunks, usesSharedProduct: legacy);
      await backend.execute('json check data.json');
      expect(chunks.join(), contains('JSON 有效：2 个节点'));
      await backend.execute('json format data.json');
      await backend.execute('json minify data.json');
      expect(backend.lastExitCode, 0);
      expect(selections, 3);
      expect(calls, isEmpty);
      expect(await file.readAsString(), '{"x":1}');
    });

    test('an invalid route cannot turn a valid file into a local success', () async {
      final file = await write('data.json', '{}');
      Future<bool> mismatch() async =>
          throw const JsonSharedException('abi_unsupported', 'Product ABI mismatch.');
      final run = (await JsonRunner.withSharedExecution(
        startShared, usesSharedProduct: mismatch,
      ).run(projectPath: project.path, entryFile: file.path))!;
      expect(await run.exitCode, 1);
      expect(await run.stdout.toList(), isEmpty);
      expect(await run.stderr.join(), 'Product ABI mismatch.');
      final chunks = <String>[];
      final backend = terminal(chunks, usesSharedProduct: mismatch);
      await backend.execute('json check data.json');
      expect(backend.lastExitCode, 1);
      expect(chunks.join(), contains('Product ABI mismatch.'));
    });

    for (final shared in [false, true]) {
      final routeName = shared ? 'shared' : 'legacy';

      test('Run cancels a pending route before a late $routeName reply', () async {
        final file = await write('data.json', '{"untouched":true}');
        final route = Completer<bool>();
        final selected = Completer<void>();
        final calls = <String>[];
        messenger.setMockMethodCallHandler(channel, (call) async {
          calls.add(call.method);
          return valid('{"late":true}');
        });
        final result = (await JsonRunner.withSharedExecution(
          startShared,
          usesSharedProduct: () {
            selected.complete();
            return route.future;
          },
        ).run(projectPath: project.path, entryFile: file.path))!;
        await selected.future;
        expect(result.cancel, isNotNull);
        final cancel = result.cancel!();
        expect(result.cancel!(), same(cancel));
        await cancel;
        expect(await result.exitCode, 130);
        route.complete(shared);
        await Future<void>.delayed(Duration.zero);
        expect(await result.stdout.toList(), isEmpty);
        expect(await result.stderr.toList(), isEmpty);
        expect(calls, isEmpty);
        expect(await file.readAsString(), '{"untouched":true}');
      });

      test('Run times out its pending route before a late $routeName reply', () async {
        final file = await write('data.json', '{}');
        final route = Completer<bool>();
        final calls = <String>[];
        messenger.setMockMethodCallHandler(channel, (call) async {
          calls.add(call.method);
          return valid('{"late":true}');
        });
        final result = (await JsonRunner.withSharedExecution(
          startShared, usesSharedProduct: () => route.future,
        ).run(projectPath: project.path, entryFile: file.path))!;
        // Use the production five-second deadline with the selector unresolved.
        // No native task or local parser may be launched by the late decision.
        expect(await result.exitCode, 124);
        route.complete(shared);
        await Future<void>.delayed(Duration.zero);
        expect(await result.stdout.toList(), isEmpty);
        expect(
          await result.stderr.join(),
          'JSON product route selection timed out.',
        );
        expect(calls, isEmpty);
        expect(await file.readAsString(), '{}');
      });

      for (final action in ['check', 'format']) {
        test('terminal $action cancels before a late $routeName route reply', () async {
          final file = await write('data.json', '{"untouched":true}');
          final route = Completer<bool>();
          final selected = Completer<void>();
          final calls = <String>[];
          messenger.setMockMethodCallHandler(channel, (call) async {
            calls.add(call.method);
            return call.arguments['action'] == 'validate' ? valid() : valid('{}');
          });
          final chunks = <String>[];
          final backend = terminal(chunks, usesSharedProduct: () {
            selected.complete();
            return route.future;
          });
          final execution = backend.execute('json $action data.json');
          await selected.future;
          expect(backend.busy, isTrue);
          await backend.interrupt();
          await execution;
          final stoppedOutput = chunks.join();
          expect(stoppedOutput, contains('^C'));
          expect(stoppedOutput, isNot(contains('untouched')));
          expect(stoppedOutput, isNot(contains('JSON 有效')));
          route.complete(shared);
          await Future<void>.delayed(Duration.zero);
          expect(chunks.join(), stoppedOutput);
          expect(calls, isEmpty);
          expect(backend.busy, isFalse);
          expect(await file.readAsString(), '{"untouched":true}');
        });
      }

      test('terminal bounds route waiting before a late $routeName reply', () async {
        final file = await write('data.json', '{}');
        final route = Completer<bool>();
        final calls = <String>[];
        messenger.setMockMethodCallHandler(channel, (call) async {
          calls.add(call.method);
          return valid('{}');
        });
        final chunks = <String>[];
        final backend = terminal(chunks, usesSharedProduct: () => route.future);
        await backend.execute('json format data.json');
        expect(backend.lastExitCode, 124);
        expect(backend.busy, isFalse);
        expect(chunks.join(), contains('JSON product route selection timed out.'));
        final timedOutOutput = chunks.join();
        route.complete(shared);
        await Future<void>.delayed(Duration.zero);
        expect(chunks.join(), timedOutOutput);
        expect(calls, isEmpty);
        expect(await file.readAsString(), '{}');
      });
    }

    test('Android resolution precedes one shared execution for each file action', () async {
      const selector = MethodChannel('qfli_json/shared_worker');
      final events = <String>[];
      messenger.setMockMethodCallHandler(selector, (call) async {
        expect(call.arguments, {'processAbi': 'arm64-v8a'});
        events.add(call.method);
        return 'shared-product';
      });
      addTearDown(() => messenger.setMockMethodCallHandler(selector, null));
      messenger.setMockMethodCallHandler(channel, (call) async {
        events.add('${call.method}:${call.arguments["action"]}');
        return invalidJson();
      });
      Future<bool> resolve() =>
          JsonSharedExecution.resolveAndroidProductRoute(Abi.androidArm64);
      final file = await write('ok.json', '{}');
      final run = (await JsonRunner.withSharedExecution(
        startShared, usesSharedProduct: resolve,
      ).run(projectPath: project.path, entryFile: file.path))!;
      expect(await run.exitCode, 1);
      expect(await run.stderr.join(), contains('Worker rejected the value.'));
      final chunks = <String>[];
      final backend = terminal(chunks, usesSharedProduct: resolve);
      for (final action in ['check', 'format']) {
        await backend.execute('json $action ok.json');
        expect(backend.lastExitCode, 1);
      }
      expect(events, [
        'resolveProductRoute', 'execute:format',
        'resolveProductRoute', 'execute:validate',
        'resolveProductRoute', 'execute:format',
      ]);
    });

    test('Run returns live streams and cancel before native output', () async {
      const source = '{"a":"雪"}';
      const formatted = '{\n    "a": "雪"\n}';
      final file = await write('data.json', source);
      final reply = Completer<Object?>();
      final started = Completer<MethodCall>();
      messenger.setMockMethodCallHandler(channel, (call) {
        started.complete(call);
        return reply.future;
      });

      final result = (await runner().run(
        projectPath: project.path,
        entryFile: file.path,
      ))!;
      final request = await started.future;
      expect(request.method, 'execute');
      expect(request.arguments['action'], 'format');
      expect(request.arguments['source'], orderedEquals(utf8.encode(source)));
      expect(request.arguments['timeoutMs'], 5000);
      expect(result.title, 'JSON 校验与预览');
      expect(result.cancel, isNotNull);
      var completed = false;
      unawaited(result.exitCode.then((_) => completed = true));
      await Future<void>.delayed(Duration.zero);
      expect(completed, isFalse);

      reply.complete(valid(formatted));
      expect(await result.exitCode, 0);
      expect(await result.stdout.join('\n'), formatted);
      expect(await result.stderr.toList(), isEmpty);
      expect(await file.readAsString(), source);
    });

    test('Run preserves worker diagnostics without parser fallback', () async {
      final file = await write('data.json', '{"locallyValid":true}');
      messenger.setMockMethodCallHandler(channel, (_) async => invalidJson());
      final result = (await runner().run(
        projectPath: project.path,
        entryFile: file.path,
      ))!;
      expect(await result.exitCode, 1);
      expect(await result.stdout.toList(), isEmpty);
      expect(
        await result.stderr.join('\n'),
        '第 2 行，第 1 列：Worker rejected the value.',
      );
    });

    test('Run reports missing worker and native timeout without fallback', () async {
      final file = await write('data.json', '{"a":1}');
      var result = (await runner().run(
        projectPath: project.path,
        entryFile: file.path,
      ))!;
      expect(await result.exitCode, 127);
      expect(await result.stdout.toList(), isEmpty);
      expect(await result.stderr.join(), contains('not installed'));

      messenger.setMockMethodCallHandler(channel, (_) async {
        throw PlatformException(code: 'timeout', message: 'Native deadline.');
      });
      result = (await runner().run(
        projectPath: project.path,
        entryFile: file.path,
      ))!;
      expect(await result.exitCode, 124);
      expect(await result.stdout.toList(), isEmpty);
      expect(await result.stderr.join(), 'Native deadline.');
      expect(await file.readAsString(), '{"a":1}');
    });

    test('Run forwards original invalid UTF-8 bytes to the worker', () async {
      final file = File(p.join(project.path, 'data.json'));
      await file.writeAsBytes([0xff, 0xfe]);
      messenger.setMockMethodCallHandler(channel, (call) async {
        expect(call.arguments['source'], orderedEquals([0xff, 0xfe]));
        return {
          'valid': null,
          'failure': 'invalidUtf8',
          'message': 'Input is not valid UTF-8.',
          'problems': <Object?>[],
          'formattedBytes': null,
        };
      });
      final result = (await runner().run(
        projectPath: project.path,
        entryFile: file.path,
      ))!;
      expect(await result.exitCode, 1);
      expect(await result.stdout.toList(), isEmpty);
      expect(await result.stderr.join(), contains('UTF-8'));
      expect(await file.readAsBytes(), orderedEquals([0xff, 0xfe]));
    });

    test('Run confines files and checks byte admission before worker start', () async {
      var calls = 0;
      messenger.setMockMethodCallHandler(channel, (_) async {
        calls++;
        return valid('{}');
      });
      final outside = await write('outside.json', '{}');
      final nested = await Directory(p.join(project.path, 'nested')).create();
      final escaped = (await runner().run(
        projectPath: nested.path,
        entryFile: outside.path,
      ))!;
      expect(await escaped.exitCode, 127);
      expect(await escaped.stderr.join(), '文件不在当前项目内');
      expect(await escaped.stdout.toList(), isEmpty);

      final large = await write('large.json', ' ' * (2 * 1024 * 1024 + 1));
      final oversized = (await runner().run(
        projectPath: project.path,
        entryFile: large.path,
      ))!;
      expect(await oversized.exitCode, 1);
      expect(await oversized.stderr.join(), contains('2 MiB'));
      expect(await oversized.stdout.toList(), isEmpty);
      final missing = (await runner().run(
        projectPath: project.path,
        entryFile: p.join(project.path, 'missing.json'),
      ))!;
      expect(await missing.exitCode, 127);
      expect(await missing.stderr.join(), contains('无法读取文件'));
      expect(await missing.stdout.toList(), isEmpty);
      expect(calls, 0);
    });

    test('Run cancellation waits for cleanup and discards late output', () async {
      final file = await write('data.json', '{}');
      final reply = Completer<Object?>();
      final stopReply = Completer<Object?>();
      final started = Completer<void>();
      final cancelling = Completer<void>();
      final calls = <MethodCall>[];
      messenger.setMockMethodCallHandler(channel, (call) {
        calls.add(call);
        if (call.method == 'cancel') {
          cancelling.complete();
          return stopReply.future;
        }
        started.complete();
        return reply.future;
      });
      final result = (await runner().run(
        projectPath: project.path,
        entryFile: file.path,
      ))!;
      // Run returns a cancellable route before attaching a backend. Exercise
      // shared cleanup only after the worker receives the execute request.
      await started.future;
      var exited = false;
      var stopped = false;
      unawaited(result.exitCode.then((_) => exited = true));
      final cancel = result.cancel!();
      unawaited(cancel.then((_) => stopped = true));
      expect(result.cancel!(), same(cancel));
      await cancelling.future;
      expect(exited, isFalse);
      expect(stopped, isFalse);
      expect(calls.map((call) => call.method), ['execute', 'cancel']);
      expect(calls[1].arguments['id'], calls[0].arguments['id']);

      reply.complete(valid('{"late":true}'));
      await Future<void>.delayed(Duration.zero);
      expect(exited, isFalse);
      expect(stopped, isFalse);
      stopReply.complete({'confirmedStop': true, 'reason': 'cancelled'});
      await cancel;
      expect(await result.exitCode, 130);
      expect(await result.stdout.toList(), isEmpty);
      expect(await result.stderr.toList(), isEmpty);
      expect(await file.readAsString(), '{}');
    });

    test('Run does not report unconfirmed cleanup as successful cancel', () async {
      final file = await write('data.json', '{}');
      final reply = Completer<Object?>();
      final started = Completer<void>();
      final calls = <MethodCall>[];
      messenger.setMockMethodCallHandler(channel, (call) async {
        calls.add(call);
        if (call.method == 'cancel') {
          return {'confirmedStop': false, 'reason': 'stop_unconfirmed'};
        }
        started.complete();
        return reply.future;
      });
      final result = (await runner().run(
        projectPath: project.path,
        entryFile: file.path,
      ))!;
      await started.future;
      await expectLater(
        result.cancel!(),
        throwsA(isA<JsonSharedException>().having(
          (error) => error.code,
          'code',
          'stop_unconfirmed',
        )),
      );
      expect(calls.map((call) => call.method), ['execute', 'cancel']);
      expect(calls[1].arguments['id'], calls[0].arguments['id']);
      expect(await result.exitCode, 1);
      reply.complete(valid('{"late":true}'));
      expect(await result.stdout.toList(), isEmpty);
      expect(await result.stderr.toList(), isEmpty);
      expect(await file.readAsString(), '{}');
    });

    test('terminal check and format use shared actions and preserve output', () async {
      const source = '{"a":[true,null]}';
      const formatted = '{\n    "a": [true, null]\n}';
      final file = await write('my data.json', source);
      final calls = <MethodCall>[];
      messenger.setMockMethodCallHandler(channel, (call) async {
        calls.add(call);
        expect(call.arguments['source'], orderedEquals(utf8.encode(source)));
        return call.arguments['action'] == 'validate'
            ? valid()
            : valid(formatted);
      });
      final chunks = <String>[];
      final backend = terminal(chunks);
      await backend.execute('json check "my data.json"');
      expect(backend.lastExitCode, 0);
      expect(chunks.join(), contains('JSON 有效：4 个节点'));
      chunks.clear();
      await backend.execute('json format "my data.json"');
      expect(backend.lastExitCode, 0);
      expect(chunks.join(), contains(formatted));
      expect(calls.map((call) => call.arguments['action']), ['validate', 'format']);
      expect(await file.readAsString(), source);

      chunks.clear();
      await backend.execute('json minify "my data.json"');
      expect(backend.lastExitCode, 0);
      expect(chunks.join(), contains(source));
      expect(calls, hasLength(2));
    });

    test('terminal worker failure preserves diagnostics and source', () async {
      final file = await write('data.json', '{}');
      messenger.setMockMethodCallHandler(channel, (_) async => invalidJson());
      final chunks = <String>[];
      final backend = terminal(chunks);
      await backend.execute('json check data.json');
      expect(backend.lastExitCode, 1);
      expect(chunks.join(), contains('第 2 行，第 1 列：Worker rejected the value.'));
      expect(chunks.join(), isNot(contains('JSON 有效')));
      expect(await file.readAsString(), '{}');
    });

    test('terminal admission rejects escapes and oversized files before start', () async {
      var calls = 0;
      messenger.setMockMethodCallHandler(channel, (_) async {
        calls++;
        return valid('{}');
      });
      final chunks = <String>[];
      final backend = terminal(chunks);
      await backend.execute('json check ../outside.json');
      expect(backend.lastExitCode, 1);
      expect(chunks.join(), contains('不能越出沙盒'));
      chunks.clear();
      await write('large.json', ' ' * (2 * 1024 * 1024 + 1));
      await backend.execute('json format large.json');
      expect(backend.lastExitCode, 1);
      expect(chunks.join(), contains('文件超过 2 MiB 上限'));
      expect(calls, 0);
    });

    test('terminal reports an unavailable worker as not run', () async {
      final file = await write('data.json', '{}');
      final chunks = <String>[];
      final backend = terminal(chunks);
      await backend.execute('json format data.json');
      expect(backend.lastExitCode, 127);
      expect(chunks.join(), contains('not installed'));
      expect(await file.readAsString(), '{}');
    });

    test('terminal attaches cancel while native result remains pending', () async {
      await write('data.json', '{}');
      final reply = Completer<Object?>();
      final stopReply = Completer<Object?>();
      final started = Completer<void>();
      final cancelling = Completer<void>();
      messenger.setMockMethodCallHandler(channel, (call) {
        if (call.method == 'cancel') {
          cancelling.complete();
          return stopReply.future;
        }
        started.complete();
        return reply.future;
      });
      final chunks = <String>[];
      final backend = terminal(chunks);
      var finished = false;
      final execution = backend.execute('json format data.json');
      unawaited(execution.then((_) => finished = true));
      await started.future;
      final stop = backend.interrupt();
      await cancelling.future;
      expect(finished, isFalse);
      stopReply.complete({'confirmedStop': true, 'reason': 'cancelled'});
      await stop;
      await execution;
      reply.complete(valid('{"late":true}'));
      await Future<void>.delayed(Duration.zero);
      expect(chunks.join(), contains('^C'));
      expect(chunks.join(), isNot(contains('late')));
      expect(backend.busy, isFalse);
    });

    test('terminal skips the worker after an interrupt before route attachment', () async {
      await write('data.json', '{}');
      final reply = Completer<Object?>();
      final calls = <String>[];
      messenger.setMockMethodCallHandler(channel, (call) async {
        calls.add(call.method);
        if (call.method == 'cancel') {
          return {'confirmedStop': true, 'reason': 'cancelled'};
        }
        return reply.future;
      });
      final chunks = <String>[];
      final backend = terminal(chunks);
      final execution = backend.execute('json check data.json');
      await backend.interrupt();
      await execution;
      reply.complete(valid());
      await Future<void>.delayed(Duration.zero);
      expect(calls, isEmpty);
      expect(chunks.join(), isNot(contains('JSON 有效')));
      expect(backend.busy, isFalse);
    });
  });
}
