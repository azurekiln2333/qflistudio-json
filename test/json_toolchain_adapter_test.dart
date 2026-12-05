import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:qfli_json/json/json_toolchain_adapter.dart';
import 'package:qfli_json/json/json_workbench.dart';

Uint8List _bytes(String source) => Uint8List.fromList(utf8.encode(source));

JsonToolchainResult _execute(JsonToolchainAction action, String source) =>
    JsonToolchainAdapter.execute(action: action, sourceBytes: _bytes(source));

void _expectParserProblems(JsonToolchainResult result, String source) {
  final expected = JsonWorkbench.inspect(source);
  expect(expected.valid, isFalse);
  expect(result.valid, isFalse);
  expect(result.succeeded, isFalse);
  expect(result.failure, JsonToolchainFailure.invalidJson);
  expect(result.formattedBytes, isNull);
  expect(result.message, expected.problems.first.message);
  expect(result.problems, hasLength(expected.problems.length));
  for (var index = 0; index < expected.problems.length; index++) {
    final actual = result.problems[index];
    final problem = expected.problems[index];
    expect(actual.message, problem.message);
    expect(actual.startOffset, problem.offset);
    expect(
      actual.endOffset,
      problem.offset < source.length ? problem.offset + 1 : problem.offset,
    );
    expect(actual.line, problem.line);
    expect(actual.column, problem.column);
  }
}

void main() {
  group('product parser and formatter parity', () {
    test('both actions preserve scalar, container and Unicode semantics', () {
      for (final source in [
        'null',
        'false',
        'true',
        '0',
        '-0',
        '1.25e-4',
        '{}',
        '[]',
        r'"\"\\\/\b\f\n\r\t\u4f60"',
        r'{"escaped":"\ud83d\ude00","key/~":[null,true]}',
        '{"emoji":"😀","text":"你好","values":[1,null,false]}',
        ' \r\n\t {"":"","😀":[]} \r\n',
      ]) {
        final engine = JsonWorkbench.inspect(source);
        expect(engine.valid, isTrue, reason: source);
        for (final action in JsonToolchainAction.values) {
          final result = _execute(action, source);
          expect(result.valid, isTrue, reason: source);
          expect(result.succeeded, isTrue);
          expect(result.failure, isNull);
          expect(result.message, isNull);
          expect(result.problems, isEmpty);
          if (action == JsonToolchainAction.format) {
            expect(
              result.formattedBytes,
              orderedEquals(utf8.encode(engine.formatted)),
            );
          } else {
            expect(result.formattedBytes, isNull);
          }
        }
      }
    });

    test('format returns exact UTF-8 bytes without added newline', () {
      const source = '{"z":[true,null],"text":"你好😀","a":1}';
      const expected =
          '{\n'
          '  "z": [\n'
          '    true,\n'
          '    null\n'
          '  ],\n'
          '  "text": "你好😀",\n'
          '  "a": 1\n'
          '}';
      final result = _execute(JsonToolchainAction.format, source);
      expect(JsonWorkbench.inspect(source).formatted, expected);
      expect(result.succeeded, isTrue);
      expect(result.formattedBytes, orderedEquals(utf8.encode(expected)));
      expect(utf8.decode(result.formattedBytes!), expected);
      expect(result.formattedBytes!.last, 0x7d);
    });

    test('duplicate and escaped duplicate keys retain engine diagnostics', () {
      for (final source in [
        '{"id":1,"id":2}',
        r'{"id":1,"\u0069d":2}',
        '{"object":{"name":"first","name":"second"}}',
      ]) {
        for (final action in JsonToolchainAction.values) {
          final result = _execute(action, source);
          _expectParserProblems(result, source);
          expect(result.problems.single.message, contains('重复的对象键'));
        }
      }
    });

    test('int64 formatting preserves precision beyond doubles', () {
      for (final literal in [
        '9007199254740993',
        '9223372036854775807',
        '-9223372036854775808',
      ]) {
        final source = '{"id":$literal}';
        final engine = JsonWorkbench.inspect(source);
        expect(engine.valid, isTrue);
        expect((engine.value as Map)['id'], int.parse(literal));
        final result = _execute(JsonToolchainAction.format, source);
        expect(result.succeeded, isTrue);
        expect(
          result.formattedBytes,
          orderedEquals(utf8.encode('{\n  "id": $literal\n}')),
        );
      }
    });

    test('invalid numbers retain engine diagnostics', () {
      for (final literal in [
        '9223372036854775808',
        '-9223372036854775809',
        '123456789012345678901234567890',
        '1e999',
        '01',
        '+1',
        '.1',
        '1.',
        '1e',
        'NaN',
        'Infinity',
      ]) {
        final source = '{"number":$literal}';
        for (final action in JsonToolchainAction.values) {
          _expectParserProblems(_execute(action, source), source);
        }
      }
    });

    test('malformed JSON never returns a formatted null placeholder', () {
      for (final source in [
        '',
        ' ',
        '[1,]',
        '{"a":1,}',
        '{a:1}',
        'true false',
        'nullx',
        '{"a" true}',
        '"unterminated',
        '"line\nbreak"',
        r'"\q"',
        r'"\uGGGG"',
      ]) {
        for (final action in JsonToolchainAction.values) {
          _expectParserProblems(_execute(action, source), source);
        }
      }
    });

    test('escaped surrogate handling follows product JSON', () {
      for (final source in [r'"\ud800"', r'"\udc00"', r'"\ud83d\ude00"']) {
        final engine = JsonWorkbench.inspect(source);
        for (final action in JsonToolchainAction.values) {
          final result = _execute(action, source);
          expect(result.valid, engine.valid);
          if (!engine.valid) {
            _expectParserProblems(result, source);
          } else {
            expect(result.succeeded, isTrue);
            expect(result.problems, isEmpty);
            if (action == JsonToolchainAction.format) {
              expect(
                result.formattedBytes,
                orderedEquals(utf8.encode(engine.formatted)),
              );
            }
          }
        }
      }
    });
  });

  group('diagnostic coordinates', () {
    test('CRLF and earlier surrogate pair retain exact UTF-16 offsets', () {
      const source = '{"emoji":"😀",\r\n "name" true}';
      final offset = source.indexOf('true');
      expect(
        utf8.encode(source.substring(0, offset)).length,
        greaterThan(offset),
      );
      for (final action in JsonToolchainAction.values) {
        final result = _execute(action, source);
        _expectParserProblems(result, source);
        final problem = result.problems.single;
        expect(problem.startOffset, offset);
        expect(problem.endOffset, offset + 1);
        expect(problem.line, 2);
        expect(problem.column, 9);
      }
    });

    test('column counts a same-line surrogate pair as two code units', () {
      const source = '{"emoji":"😀", "name" true}';
      final offset = source.indexOf('true');
      final result = _execute(JsonToolchainAction.validate, source);
      _expectParserProblems(result, source);
      expect(result.problems.single.line, 1);
      expect(result.problems.single.column, offset + 1);
      expect(source.substring(0, offset).runes.length, offset - 1);
    });

    test('EOF diagnostics have an empty half-open range', () {
      const source = '{"a":';
      for (final action in JsonToolchainAction.values) {
        final result = _execute(action, source);
        _expectParserProblems(result, source);
        expect(result.problems.single.startOffset, source.length);
        expect(result.problems.single.endOffset, source.length);
      }
    });
  });

  group('byte and resource boundaries', () {
    test('strict UTF-8 refusal has no fabricated JSON source position', () {
      for (final malformed in [
        [0xff, 0xfe],
        [0xc3, 0x28],
        [0xe2, 0x82],
        [0xc0, 0xaf],
        [0xed, 0xa0, 0x80],
        [0xf4, 0x90, 0x80, 0x80],
      ]) {
        final bytes = Uint8List.fromList(malformed);
        final original = Uint8List.fromList(bytes);
        for (final action in JsonToolchainAction.values) {
          final result = JsonToolchainAdapter.execute(
            action: action,
            sourceBytes: bytes,
          );
          expect(result.valid, isNull);
          expect(result.succeeded, isFalse);
          expect(result.failure, JsonToolchainFailure.invalidUtf8);
          expect(result.message, 'Input is not valid UTF-8.');
          expect(result.problems, isEmpty);
          expect(result.formattedBytes, isNull);
          expect(bytes, orderedEquals(original));
        }
      }
    });

    test('the existing 2 MiB file-byte cap accepts its exact boundary', () {
      expect(JsonToolchainAdapter.maximumInputBytes, 2 * 1024 * 1024);
      const cap = JsonToolchainAdapter.maximumInputBytes;
      final source = '"${'x' * (cap - 2)}"';
      final bytes = _bytes(source);
      expect(bytes.length, cap);
      expect(source.length, JsonWorkbench.maximumLength);
      expect(JsonWorkbench.inspect(source).valid, isTrue);
      final result = JsonToolchainAdapter.execute(
        action: JsonToolchainAction.validate,
        sourceBytes: bytes,
      );
      expect(result.succeeded, isTrue);
      expect(result.formattedBytes, isNull);
    });

    test('byte overflow is refused before decoding or parser inspection', () {
      final bytes = Uint8List(JsonToolchainAdapter.maximumInputBytes + 1);
      bytes[0] = 0xff;
      final original = Uint8List.fromList(bytes);
      for (final action in JsonToolchainAction.values) {
        final result = JsonToolchainAdapter.execute(
          action: action,
          sourceBytes: bytes,
        );
        expect(result.valid, isNull);
        expect(result.failure, JsonToolchainFailure.inputTooLarge);
        expect(result.message, 'Input exceeds the 2 MiB UTF-8 byte limit.');
        expect(result.problems, isEmpty);
        expect(result.formattedBytes, isNull);
        expect(result.succeeded, isFalse);
        expect(bytes, orderedEquals(original));
      }
    });

    test('UTF-8 bytes and parser UTF-16 input length are separate limits', () {
      final source = '"${'界' * 700000}"';
      final bytes = _bytes(source);
      expect(source.length, lessThan(JsonWorkbench.maximumLength));
      expect(
        bytes.length,
        greaterThan(JsonToolchainAdapter.maximumInputBytes),
      );
      expect(JsonWorkbench.inspect(source).valid, isTrue);
      final result = JsonToolchainAdapter.execute(
        action: JsonToolchainAction.validate,
        sourceBytes: bytes,
      );
      expect(result.valid, isNull);
      expect(result.failure, JsonToolchainFailure.inputTooLarge);
      expect(result.problems, isEmpty);
    });

    test('depth 128 is valid and depth 129 preserves the parser refusal', () {
      expect(JsonWorkbench.maximumDepth, 128);
      final allowed = '${'[' * 128}0${']' * 128}';
      final refused = '${'[' * 129}0${']' * 129}';
      expect(JsonWorkbench.inspect(allowed).valid, isTrue);
      for (final action in JsonToolchainAction.values) {
        expect(_execute(action, allowed).succeeded, isTrue);
        final result = _execute(action, refused);
        _expectParserProblems(result, refused);
        expect(result.problems.single.message, contains('128'));
      }
    });

    test('node cap counts the root and preserves parser positions', () {
      expect(JsonWorkbench.maximumNodes, 50000);
      final allowed = '[${List.filled(49999, '0').join(',')}]';
      final refused = '[${List.filled(50000, '0').join(',')}]';
      final engine = JsonWorkbench.inspect(allowed);
      expect(engine.valid, isTrue);
      expect(engine.nodes, hasLength(50000));
      expect(_execute(JsonToolchainAction.validate, allowed).succeeded, isTrue);
      for (final action in JsonToolchainAction.values) {
        final result = _execute(action, refused);
        _expectParserProblems(result, refused);
        expect(result.problems.single.message, contains('50000'));
      }
    });

    test('format expansion fails without changing JSON validity', () {
      expect(JsonWorkbench.maximumOutputLength, 4 * 1024 * 1024);
      final nestedPrefix = '[' * 100;
      final nestedSuffix = ']' * 100;
      final quotedValue = '"${'x' * 100}"';
      final source =
          '$nestedPrefix'
          '[${List.filled(15000, quotedValue).join(',')}]'
          '$nestedSuffix';
      final bytes = _bytes(source);
      final original = Uint8List.fromList(bytes);
      expect(bytes.length, lessThan(JsonToolchainAdapter.maximumInputBytes));
      final engine = JsonWorkbench.inspect(source);
      expect(engine.valid, isTrue);
      expect(
        () => engine.formatted,
        throwsA(
          isA<FormatException>().having(
            (error) => error.message,
            'limit',
            contains('4 Mi'),
          ),
        ),
      );
      final validation = JsonToolchainAdapter.execute(
        action: JsonToolchainAction.validate,
        sourceBytes: bytes,
      );
      expect(validation.succeeded, isTrue);
      expect(validation.formattedBytes, isNull);
      final formatting = JsonToolchainAdapter.execute(
        action: JsonToolchainAction.format,
        sourceBytes: bytes,
      );
      expect(formatting.valid, isTrue);
      expect(formatting.succeeded, isFalse);
      expect(formatting.failure, JsonToolchainFailure.outputTooLarge);
      expect(formatting.message, contains('4 Mi'));
      expect(formatting.problems, isEmpty);
      expect(formatting.formattedBytes, isNull);
      expect(bytes, orderedEquals(original));
    });
  });

  group('immutability', () {
    test('success and refusal leave source bytes unchanged', () {
      for (final source in ['{"a":[true,null],"emoji":"😀"}', '{"a":1,"a":2}']) {
        final bytes = _bytes(source);
        final original = Uint8List.fromList(bytes);
        for (final action in JsonToolchainAction.values) {
          JsonToolchainAdapter.execute(action: action, sourceBytes: bytes);
          expect(bytes, orderedEquals(original));
        }
      }
    });

    test('result collections are immutable and independent of input', () {
      final source = _bytes('{"value":1}');
      final formatted = JsonToolchainAdapter.execute(
        action: JsonToolchainAction.format,
        sourceBytes: source,
      );
      final expected = List<int>.from(formatted.formattedBytes!);
      source.fillRange(0, source.length, 0);
      expect(formatted.formattedBytes, orderedEquals(expected));
      expect(() => formatted.formattedBytes!.add(0), throwsUnsupportedError);
      expect(() => formatted.formattedBytes![0] = 0, throwsUnsupportedError);
      final invalid = _execute(JsonToolchainAction.validate, '{"a":');
      final problem = invalid.problems.single;
      expect(() => invalid.problems.clear(), throwsUnsupportedError);
      expect(() => invalid.problems[0] = problem, throwsUnsupportedError);
      expect(() => formatted.problems.add(problem), throwsUnsupportedError);
    });
  });
}
