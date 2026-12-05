import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:qfli_json/json/json_ohos_toolchain_bridge.dart';
import 'package:qfli_json/json/json_toolchain_adapter.dart';
import 'package:qfli_studio_core/interop/interop_protocol.dart';
import 'package:qfli_studio_core/interop/interop_zip.dart';

Uint8List _bytes(String text) => Uint8List.fromList(utf8.encode(text));

Future<Map> _execute(JsonToolchainAction action, String source) async =>
    (await JsonOhosToolchainTask.execute(action, _bytes(source)).result)! as Map;

Future<Uint8List> _zip(List<InteropPayloadFile> files) async {
  final directory = await Directory.systemTemp.createTemp('json-ohos-bridge-');
  addTearDown(() => directory.delete(recursive: true));
  final path = await writePayloadZip(
    cacheDirectory: directory.path,
    sessionId: '0123456789abcdef0123456789abcdef',
    files: files,
  );
  return File(path).readAsBytes();
}

void _expectReply(Map reply, JsonToolchainResult expected, int exitCode) {
  expect(
    reply.keys,
    unorderedEquals([
      'exitCode',
      'text',
      'diagnostics',
      if (expected.formattedBytes != null) 'formatted',
    ]),
  );
  expect(reply['exitCode'], exitCode);
  expect(reply['text'], expected.message ?? 'JSON is valid.');
  final diagnostics = _bytes(
    jsonEncode({
      'valid': expected.valid,
      'failure': expected.failure?.name,
      'message': expected.message,
      'problems': [
        for (final problem in expected.problems)
          {
            'message': problem.message,
            'startOffset': problem.startOffset,
            'endOffset': problem.endOffset,
            'line': problem.line,
            'column': problem.column,
          },
      ],
    }),
  );
  expect(reply['diagnostics'], orderedEquals(diagnostics));
  if (expected.formattedBytes case final formatted?) {
    expect(reply['formatted'], orderedEquals(formatted));
  }
}

void main() {
  test('non-OHOS startup does not require a native receiver', () async {
    await JsonOhosToolchainBridge.install();
  });

  test('format worker returns complete bytes and exact private diagnostics', () async {
    const source = '{"emoji":"😀","list":[true,null,9007199254740993]}';
    final expected = JsonToolchainAdapter.execute(
      action: JsonToolchainAction.format,
      sourceBytes: _bytes(source),
    );
    final reply = await _execute(JsonToolchainAction.format, source);
    expect(reply['exitCode'], 0);
    expect(reply['formatted'], orderedEquals(expected.formattedBytes!));
    final diagnostics = reply['diagnostics'] as Uint8List;
    expect(diagnostics.last, isNot(10));
    expect(jsonDecode(utf8.decode(diagnostics)), {
      'valid': true,
      'failure': null,
      'message': null,
      'problems': [],
    });
  });

  test('validate has no formatted artifact and retains UTF-16 diagnostics', () async {
    const source = '{"emoji":"😀",\r\n "name" true}';
    final expected = JsonToolchainAdapter.execute(
      action: JsonToolchainAction.validate,
      sourceBytes: _bytes(source),
    );
    final reply = await _execute(JsonToolchainAction.validate, source);
    expect(reply['exitCode'], 1);
    expect(reply.containsKey('formatted'), isFalse);
    final diagnostics =
        jsonDecode(utf8.decode(reply['diagnostics'] as Uint8List)) as Map;
    final problems = diagnostics['problems'] as List;
    expect(problems, [
      for (final problem in expected.problems)
        {
          'message': problem.message,
          'startOffset': problem.startOffset,
          'endOffset': problem.endOffset,
          'line': problem.line,
          'column': problem.column,
        },
    ]);
    expect((problems.single as Map)['startOffset'], source.indexOf('true'));
  });

  test('strict UTF-8 failure does not fabricate parser positions', () async {
    final reply =
        (await JsonOhosToolchainTask.execute(
              JsonToolchainAction.validate,
              Uint8List.fromList([0xff]),
            ).result)!
            as Map;
    expect(reply['exitCode'], 2);
    expect(reply.containsKey('formatted'), isFalse);
    final diagnostics =
        jsonDecode(utf8.decode(reply['diagnostics'] as Uint8List)) as Map;
    expect(diagnostics['valid'], isNull);
    expect(diagnostics['failure'], 'invalidUtf8');
    expect(diagnostics['problems'], isEmpty);
  });

  test('invalid archives fail after worker exit without leaking details', () async {
    final task = JsonOhosToolchainTask.inspectArchive(_bytes('private source'));
    await expectLater(
      task.result,
      throwsA(
        isA<PlatformException>().having(
          (error) => error.code,
          'code',
          'INVALID_PAYLOAD',
        ),
      ),
    );
    await task.cancel();
    await task.cancel();
  });

  test('immediate cancellation fences a worker still being spawned', () async {
    final items = List.filled(49999, '0').join(',');
    final task = JsonOhosToolchainTask.execute(
      JsonToolchainAction.format,
      _bytes('[$items]'),
    );
    final result = expectLater(
      task.result,
      throwsA(
        isA<PlatformException>().having(
          (error) => error.code,
          'code',
          'CANCELLED',
        ),
      ),
    );
    final first = task.cancel();
    final repeated = task.cancel();
    expect(identical(first, repeated), isTrue);
    await first;
    await result;
    // A fresh task is usable after the previous worker and ports have exited.
    expect((await _execute(JsonToolchainAction.validate, 'null'))['exitCode'], 0);
  });

  test('Core archive bytes survive the worker handoff to both operations', () async {
    const source = '{"emoji":"😀","id":9223372036854775807,"items":[true,null,1.25]}';
    final archive = await _zip([
      InteropPayloadFile(path: 'other.json', content: _bytes('{"unused":true}')),
      InteropPayloadFile(path: 'src/data.json', content: _bytes(source)),
    ]);
    final task = JsonOhosToolchainTask.inspectArchive(archive);
    archive.fillRange(0, archive.length, 0xff);
    final files = (await task.result)! as List;
    expect(files.map((file) => (file as Map)['path']), [
      'other.json',
      'src/data.json',
    ]);
    final bytes = (files.last as Map)['bytes']! as Uint8List;
    expect(bytes, orderedEquals(_bytes(source)));
    for (final action in JsonToolchainAction.values) {
      final reply =
          (await JsonOhosToolchainTask.execute(action, bytes).result)! as Map;
      _expectReply(
        reply,
        JsonToolchainAdapter.execute(
          action: action,
          sourceBytes: _bytes(source),
        ),
        0,
      );
    }
    expect(bytes, orderedEquals(_bytes(source)));
    await task.cancel();
    await task.cancel();
  });

  test('archived invalid sources preserve exact product failures and positions', () async {
    final sources = <Uint8List>[
      _bytes('{"emoji":"😀",\r\n "name" true}'),
      _bytes('{"emoji":"😀","name":1,"name":2}'),
      _bytes('{"id":9223372036854775809}'),
      Uint8List.fromList([0xff]),
    ];
    final archive = await _zip([
      for (var index = 0; index < sources.length; index++)
        InteropPayloadFile(path: 'case$index.json', content: sources[index]),
    ]);
    final files =
        (await JsonOhosToolchainTask.inspectArchive(archive).result)! as List;
    expect(files, hasLength(sources.length));
    for (var index = 0; index < sources.length; index++) {
      final file = files[index] as Map;
      expect(file['path'], 'case$index.json');
      final bytes = file['bytes']! as Uint8List;
      expect(bytes, orderedEquals(sources[index]));
      for (final action in JsonToolchainAction.values) {
        final reply =
            (await JsonOhosToolchainTask.execute(action, bytes).result)! as Map;
        _expectReply(
          reply,
          JsonToolchainAdapter.execute(
            action: action,
            sourceBytes: sources[index],
          ),
          index == sources.length - 1 ? 2 : 1,
        );
      }
    }
  });

  test('archive cancellation settles before a fresh archive-to-format handoff', () async {
    final source = '[${List.filled(49999, '0').join(',')}]';
    final archive = await _zip([
      InteropPayloadFile(path: 'data.json', content: _bytes(source)),
    ]);
    final task = JsonOhosToolchainTask.inspectArchive(archive);
    final result = expectLater(
      task.result,
      throwsA(
        isA<PlatformException>().having(
          (error) => error.code,
          'code',
          'CANCELLED',
        ),
      ),
    );
    final first = task.cancel();
    expect(identical(first, task.cancel()), isTrue);
    await first;
    await result;
    await task.cancel();
    final files =
        (await JsonOhosToolchainTask.inspectArchive(archive).result)! as List;
    final bytes = (files.single as Map)['bytes']! as Uint8List;
    final reply =
        (await JsonOhosToolchainTask.execute(
              JsonToolchainAction.format,
              bytes,
            ).result)!
            as Map;
    _expectReply(
      reply,
      JsonToolchainAdapter.execute(
        action: JsonToolchainAction.format,
        sourceBytes: _bytes(source),
      ),
      0,
    );
  });

  test('worker owns an immutable copy of its input', () async {
    final source = _bytes('{"id":9223372036854775807}');
    final task = JsonOhosToolchainTask.execute(JsonToolchainAction.format, source);
    source.fillRange(0, source.length, 0xff);
    final reply = (await task.result)! as Map;
    expect(
      utf8.decode(reply['formatted'] as Uint8List),
      '{\n  "id": 9223372036854775807\n}',
    );
    await task.cancel();
  });
}
