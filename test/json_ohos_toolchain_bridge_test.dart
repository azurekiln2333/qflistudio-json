import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:qfli_json/json/json_ohos_toolchain_bridge.dart';
import 'package:qfli_json/json/json_toolchain_adapter.dart';

Uint8List _bytes(String text) => Uint8List.fromList(utf8.encode(text));

Future<Map> _execute(JsonToolchainAction action, String source) async =>
    (await JsonOhosToolchainTask.execute(action, _bytes(source)).result)! as Map;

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
