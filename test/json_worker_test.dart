import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:path/path.dart' as p;
import 'package:qfli_json/json/json_toolchain_adapter.dart';
import 'package:qfli_json/json/json_workbench.dart';

const _maximumResponseBytes = 64 * 1024;
const _artifactName = 'formatted-document.json';
const _responseKeys = ['valid', 'failure', 'message', 'problems'];
const _problemKeys = [
  'message',
  'startOffset',
  'endOffset',
  'line',
  'column',
];

Uint8List _bytes(String source) => Uint8List.fromList(utf8.encode(source));

Map<String, Object?> _semantic(JsonToolchainResult result) => {
  'valid': result.valid,
  'failure': result.failure?.name,
  'message': result.message,
  'problems': [
    for (final problem in result.problems)
      {
        'message': problem.message,
        'startOffset': problem.startOffset,
        'endOffset': problem.endOffset,
        'line': problem.line,
        'column': problem.column,
      },
  ],
};

String _cloudDartExecutable() {
  final name = Platform.isWindows ? 'dart.exe' : 'dart';
  final resolved = Platform.resolvedExecutable;
  final flutterRoot = Platform.environment['FLUTTER_ROOT'];
  final candidates = [
    if (p.basename(resolved) == name) resolved,
    if (flutterRoot != null)
      p.join(flutterRoot, 'bin', 'cache', 'dart-sdk', 'bin', name),
    // Flutter tests run in flutter_tester, not the standalone Dart VM.
    p.join(
      p.dirname(resolved),
      '..',
      '..',
      '..',
      'dart-sdk',
      'bin',
      name,
    ),
  ];
  for (final candidate in candidates) {
    if (File(candidate).existsSync()) return p.normalize(p.absolute(candidate));
  }
  throw StateError('The hosted Flutter checkout has no standalone Dart VM.');
}

class _WorkerResult {
  const _WorkerResult(this.code, this.output, this.errors);

  final int code;
  final List<int> output;
  final List<int> errors;

  Map<String, Object?> get response =>
      (jsonDecode(utf8.decode(output, allowMalformed: false)) as Map)
          .cast<String, Object?>();
}

class _RunningWorker {
  _RunningWorker(this.process) {
    _stdout = process.stdout.fold<List<int>>(
      observedOutput,
      (bytes, chunk) {
        bytes.addAll(chunk);
        if (!_firstOutput.isCompleted) _firstOutput.complete();
        return bytes;
      },
    );
    _stderr = process.stderr.fold<List<int>>(
      <int>[],
      (bytes, chunk) => bytes..addAll(chunk),
    );
    _status = process.exitCode.then((code) {
      exited = true;
      return code;
    });
  }

  final Process process;
  final observedOutput = <int>[];
  final _firstOutput = Completer<void>();
  Future<void> get firstOutput => _firstOutput.future;
  bool exited = false;
  late final Future<List<int>> _stdout;
  late final Future<List<int>> _stderr;
  late final Future<int> _status;

  Future<_WorkerResult> finish() async {
    final code = await _status.timeout(const Duration(seconds: 60));
    final result = _WorkerResult(code, await _stdout, await _stderr);
    _expectProtocol(result);
    return result;
  }

  Future<void> dispose() async {
    if (!exited) process.kill(ProcessSignal.sigkill);
    await _status.timeout(const Duration(seconds: 10));
    await _stdout;
    await _stderr;
  }
}

void _expectProtocol(_WorkerResult result) {
  expect(result.errors, isEmpty, reason: utf8.decode(result.errors));
  expect(result.output, isNotEmpty);
  expect(result.output.length, lessThanOrEqualTo(_maximumResponseBytes));
  final text = utf8.decode(result.output, allowMalformed: false);
  expect(text, startsWith('{'));
  expect(text, endsWith('}'));
  expect(text, isNot(contains('\n')));
  expect(text, isNot(contains('\r')));
  // Decoding the whole stream rejects a second object and any public JSONL.
  final response = result.response;
  expect(response.keys, unorderedEquals(_responseKeys));
  expect(response['valid'], anyOf(isNull, isA<bool>()));
  expect(response['message'], anyOf(isNull, isA<String>()));
  expect(response['problems'], isA<List>());
  for (final problem in response['problems']! as List) {
    expect(problem, isA<Map>());
    final fields = problem as Map;
    expect(fields.keys, unorderedEquals(_problemKeys));
    expect(fields['message'], isA<String>());
    for (final key in ['startOffset', 'endOffset', 'line', 'column']) {
      expect(fields[key], isA<int>());
    }
    expect(fields['startOffset'], greaterThanOrEqualTo(0));
    expect(fields['endOffset'], greaterThanOrEqualTo(fields['startOffset']));
    expect(fields['line'], greaterThanOrEqualTo(1));
    expect(fields['column'], greaterThanOrEqualTo(1));
  }
  expect(
    result.code,
    switch (response['failure']) {
      null => 0,
      'invalidJson' => 1,
      'invalidUtf8' => 2,
      'inputTooLarge' => 3,
      'outputTooLarge' => 4,
      'internal' => 70,
      _ => throw StateError('Unknown private failure classification.'),
    },
  );
  if (result.code == 0) {
    expect(response['valid'], isTrue);
    expect(response['message'], isNull);
    expect(response['problems'], isEmpty);
  } else {
    expect(
      response['message'],
      isA<String>().having((v) => v.length, 'length', greaterThan(0)),
    );
  }
}

void _expectInternal(_WorkerResult result) {
  expect(result.code, 70);
  expect(result.response['valid'], isNull);
  expect(result.response['failure'], 'internal');
  expect(result.response['problems'], isEmpty);
}

void _expectEmpty(Directory directory) {
  expect(directory.listSync(followLinks: false), isEmpty);
}

void _expectArtifact(Directory directory, List<int> expected) {
  final entries = directory.listSync(followLinks: false);
  expect(entries, hasLength(1));
  final file = File(p.join(directory.path, _artifactName));
  expect(p.basename(entries.single.path), _artifactName);
  expect(
    FileSystemEntity.typeSync(file.path, followLinks: false),
    FileSystemEntityType.file,
  );
  expect(file.readAsBytesSync(), orderedEquals(expected));
  if (!Platform.isWindows) expect(file.statSync().mode & 0x1ff, 0x180);
}

void _workerTest(
  String description,
  Future<void> Function() body, {
  Object? skip,
}) {
  test(
    description,
    body,
    timeout: const Timeout(Duration(minutes: 2)),
    skip: skip,
  );
}

void main() {
  late String runtime;
  late String workerEntry;
  late Directory root;
  late Directory project;
  late Directory output;

  setUpAll(() {
    // These tests execute real product subprocesses. Never run them locally or
    // on a self-hosted runner; this is not a substitute for Android device CI.
    expect(Platform.environment['GITHUB_ACTIONS'], 'true');
    expect(Platform.environment['RUNNER_ENVIRONMENT'], 'github-hosted');
    runtime = _cloudDartExecutable();
    workerEntry = p.absolute('toolchain', 'json_worker.dart');
    expect(File(workerEntry).existsSync(), isTrue);
  });

  setUp(() {
    root = Directory.systemTemp.createTempSync('qfli_json_worker_');
    project = Directory(p.join(root.path, 'project'))..createSync();
    output = Directory(p.join(root.path, 'private-output'))..createSync();
  });

  tearDown(() async {
    await root.delete(recursive: true);
  });

  Future<_RunningWorker> start({
    String action = 'validate',
    List<String>? arguments,
    String? entry,
    String mask = '0077',
  }) async {
    final argv = [
      '--disable-dart-dev',
      entry ?? workerEntry,
      ...?arguments,
      if (arguments == null) ...[
        '--action',
        action,
        '--output-dir',
        output.path,
      ],
    ];
    final process = await Process.start(
      Platform.isWindows ? runtime : '/bin/sh',
      Platform.isWindows
          ? argv
          : [
              '-c',
              // Fixed cloud-test launcher only. Production's C driver sets
              // umask in its child, then directly execs its pinned VM.
              'umask $mask; exec "\$@"',
              'json-worker-cloud-test',
              runtime,
              ...argv,
            ],
      workingDirectory: project.path,
      environment: const {
        'DART_SUPPRESS_ANALYTICS': 'true',
        'FLUTTER_SUPPRESS_ANALYTICS': 'true',
      },
    );
    final running = _RunningWorker(process);
    addTearDown(running.dispose);
    return running;
  }

  Future<_WorkerResult> run(
    List<int> source, {
    String action = 'validate',
    List<String>? arguments,
    String? entry,
    String mask = '0077',
  }) async {
    final running = await start(
      action: action,
      arguments: arguments,
      entry: entry,
      mask: mask,
    );
    running.process.stdin.add(source);
    await running.process.stdin.close();
    return running.finish();
  }

  group('private worker subprocess', () {
    _workerTest('validate returns only semantics and leaves all input files unchanged', () async {
      const source = '{"text":"你好😀","uri":"https://example.invalid","items":[true,null]}';
      final bytes = _bytes(source);
      final original = Uint8List.fromList(bytes);
      final sourceFile = File(p.join(project.path, 'source.json'))
        ..writeAsBytesSync(bytes);
      final stdinFile = File(p.join(project.path, 'input.txt'))
        ..writeAsStringSync('must not be read as worker stdin');
      final result = await run(bytes);
      expect(result.code, 0);
      expect(result.response, {
        'valid': true,
        'failure': null,
        'message': null,
        'problems': [],
      });
      expect(result.output.length, lessThan(100));
      expect(bytes, orderedEquals(original));
      expect(sourceFile.readAsBytesSync(), orderedEquals(original));
      expect(stdinFile.readAsStringSync(), 'must not be read as worker stdin');
      expect(project.listSync(), hasLength(2));
      _expectEmpty(output);
    });

    _workerTest('format publishes exact complete bytes without a newline, then replies', () async {
      const source = '{"z":[true,null],"text":"你好😀","id":9007199254740993}';
      const expected = '{\n'
          '  "z": [\n'
          '    true,\n'
          '    null\n'
          '  ],\n'
          '  "text": "你好😀",\n'
          '  "id": 9007199254740993\n'
          '}';
      final file = File(p.join(project.path, 'source.json'))
        ..writeAsStringSync(source);
      final running = await start(action: 'format');
      running.process.stdin.add(_bytes(source));
      await running.process.stdin.close();
      await running.firstOutput.timeout(const Duration(seconds: 60));
      _expectArtifact(output, _bytes(expected));
      final result = await running.finish();
      expect(result.code, 0);
      _expectArtifact(output, _bytes(expected));
      expect(file.readAsStringSync(), source);
      expect(project.listSync(), hasLength(1));
      expect(utf8.decode(result.output), isNot(contains('formatted-document')));
      expect(result.output.length, lessThan(100));
    });

    _workerTest('scalar, BOM and surrogate operations match the product engine', () async {
      var index = 0;
      for (final source in [
        'null',
        'false',
        '-0',
        '1.25e-4',
        r'"\ud800"',
        r'"\udc00"',
        r'"\ud83d\ude00"',
        '\ufeff{"text":"你好😀"}',
      ]) {
        final bytes = _bytes(source);
        final validation = await run(bytes);
        final expected = JsonToolchainAdapter.execute(
          action: JsonToolchainAction.validate,
          sourceBytes: bytes,
        );
        expect(validation.response, _semantic(expected));
        _expectEmpty(output);
        final formattedDirectory = Directory(
          p.join(root.path, 'format-${index++}'),
        )..createSync();
        final formatted = JsonToolchainAdapter.execute(
          action: JsonToolchainAction.format,
          sourceBytes: bytes,
        );
        final result = await run(bytes, arguments: [
          '--action', 'format', '--output-dir', formattedDirectory.path,
        ]);
        expect(result.response, _semantic(formatted));
        if (formatted.succeeded) {
          _expectArtifact(formattedDirectory, formatted.formattedBytes!);
        } else {
          _expectEmpty(formattedDirectory);
        }
      }
      // A valid JSON null must not be confused with absent output.
      final formatting = await run(_bytes('null'), action: 'format');
      expect(formatting.code, 0);
      _expectArtifact(output, _bytes('null'));
    });

    _workerTest('syntax, escaped duplicate and number failures retain exact diagnostics', () async {
      for (final source in [
        '',
        '[1,]',
        r'{"id":1,"\u0069d":2}',
        '{"n":9223372036854775808}',
        '{"n":1e999}',
        'true false',
        'import "dart:io"; void main() { File("executed").createSync(); }',
      ]) {
        for (final action in JsonToolchainAction.values) {
          final bytes = _bytes(source);
          final result = await run(bytes, action: action.name);
          expect(result.code, 1);
          expect(
            result.response,
            _semantic(
              JsonToolchainAdapter.execute(action: action, sourceBytes: bytes),
            ),
          );
          _expectEmpty(output);
          _expectEmpty(project);
        }
      }
    });

    _workerTest('problem ranges preserve CRLF, same-line UTF-16 and EOF coordinates', () async {
      for (final source in [
        '{"emoji":"😀",\r\n "name" true}',
        '{"emoji":"😀", "name" true}',
        '{"a":',
      ]) {
        final result = await run(_bytes(source), action: 'format');
        expect(result.code, 1);
        final problem = (result.response['problems']! as List).single as Map;
        final eof = source.endsWith(':');
        final offset = eof ? source.length : source.indexOf('true');
        expect(problem['startOffset'], offset);
        expect(problem['endOffset'], eof ? offset : offset + 1);
        expect(problem['line'], source.contains('\r\n') ? 2 : 1);
        expect(problem['column'], source.contains('\r\n') ? 9 : offset + 1);
        _expectEmpty(output);
      }
    });

    _workerTest('malformed UTF-8 has exit 2 and no fabricated source position', () async {
      for (final source in [
        [0xff, 0xfe],
        [0xc3, 0x28],
        [0xe2, 0x82],
        [0xc0, 0xaf],
        [0xed, 0xa0, 0x80],
        [0xf4, 0x90, 0x80, 0x80],
      ]) {
        final result = await run(source, action: 'format');
        expect(result.code, 2);
        expect(result.response, {
          'valid': null,
          'failure': 'invalidUtf8',
          'message': 'Input is not valid UTF-8.',
          'problems': [],
        });
        _expectEmpty(output);
      }
    });

    _workerTest('stdin waits for EOF and never reads input.txt or a valid prefix', () async {
      File(p.join(project.path, 'input.txt')).writeAsStringSync('null');
      final running = await start(action: 'format');
      running.process.stdin.add(_bytes('{"value":"😀"}'));
      await running.process.stdin.flush();
      await Future<void>.delayed(const Duration(milliseconds: 300));
      expect(running.exited, isFalse);
      expect(running.observedOutput, isEmpty);
      _expectEmpty(output);
      running.process.stdin.add(_bytes(' trailing'));
      await running.process.stdin.close();
      final result = await running.finish();
      expect(result.code, 1);
      _expectEmpty(output);
      final empty = await run(const []);
      expect(empty.code, 1);
      _expectEmpty(output);
    });

    _workerTest('UTF-8 sequences split across writes are retained as raw bytes', () async {
      const source = '{"text":"你好😀"}';
      final bytes = _bytes(source);
      final running = await start(action: 'format');
      for (final byte in bytes) {
        running.process.stdin.add([byte]);
        await running.process.stdin.flush();
      }
      await running.process.stdin.close();
      expect((await running.finish()).code, 0);
      _expectArtifact(output, _bytes(JsonWorkbench.inspect(source).formatted));
    });

    _workerTest('exact 2 MiB input is accepted without putting the document in stdout', () async {
      const cap = JsonToolchainAdapter.maximumInputBytes;
      expect(cap, 2097152);
      final bytes = _bytes('"${'x' * (cap - 2)}"');
      expect(bytes.length, cap);
      expect((await run(bytes)).code, 0);
      _expectEmpty(output);
      final result = await run(bytes, action: 'format');
      expect(result.code, 0);
      expect(result.output.length, lessThan(100));
      _expectArtifact(output, bytes);
    });

    _workerTest('byte overflow wins over malformed UTF-8 and still consumes to EOF', () async {
      final source = Uint8List(JsonToolchainAdapter.maximumInputBytes + 1);
      source[0] = 0xff;
      final running = await start(action: 'format');
      running.process.stdin.add(source);
      await running.process.stdin.flush();
      await Future<void>.delayed(const Duration(milliseconds: 300));
      expect(running.exited, isFalse);
      expect(running.observedOutput, isEmpty);
      _expectEmpty(output);
      await running.process.stdin.close();
      final result = await running.finish();
      expect(result.code, 3);
      expect(result.response, {
        'valid': null,
        'failure': 'inputTooLarge',
        'message': 'Input exceeds the 2 MiB UTF-8 byte limit.',
        'problems': [],
      });
      _expectEmpty(output);
    });

    _workerTest('byte cap is not replaced by a UTF-16 input-length check', () async {
      final source = '"${'界' * 700000}"';
      expect(source.length, lessThan(JsonWorkbench.maximumLength));
      final bytes = _bytes(source);
      expect(bytes.length, greaterThan(JsonToolchainAdapter.maximumInputBytes));
      expect((await run(bytes)).code, 3);
      _expectEmpty(output);
    });

    _workerTest('depth and node budgets keep the product refusal and create no output', () async {
      for (final source in [
        '${'[' * 128}0${']' * 128}',
        '[${List.filled(49999, '0').join(',')}]',
      ]) {
        expect((await run(_bytes(source))).code, 0);
        _expectEmpty(output);
      }
      for (final source in [
        '${'[' * 129}0${']' * 129}',
        '[${List.filled(50000, '0').join(',')}]',
      ]) {
        final bytes = _bytes(source);
        final result = await run(bytes, action: 'format');
        expect(result.code, 1);
        expect(
          result.response,
          _semantic(
            JsonToolchainAdapter.execute(
              action: JsonToolchainAction.format,
              sourceBytes: bytes,
            ),
          ),
        );
        _expectEmpty(output);
      }
    });

    _workerTest('format expansion exits 4 with valid true and never a partial artifact', () async {
      final source = '${'[' * 100}'
          '[${List.filled(15000, '"${'x' * 100}"').join(',')}]'
          '${']' * 100}';
      final bytes = _bytes(source);
      final original = Uint8List.fromList(bytes);
      expect(bytes.length, lessThan(JsonToolchainAdapter.maximumInputBytes));
      expect((await run(bytes)).code, 0);
      _expectEmpty(output);
      final result = await run(bytes, action: 'format');
      expect(result.code, 4);
      expect(result.response['valid'], isTrue);
      expect(result.response['message'], contains('4 Mi'));
      expect(result.response['problems'], isEmpty);
      expect(bytes, orderedEquals(original));
      _expectEmpty(output);
    });

    _workerTest('complete diagnostic at the protocol byte boundary is not truncated', () async {
      String sourceFor(int length) {
        final key = 'x' * length;
        return '{"$key":0,"$key":1}';
      }

      int encodedLength(int length) => utf8.encode(
        jsonEncode(
          _semantic(
            JsonToolchainAdapter.execute(
              action: JsonToolchainAction.format,
              sourceBytes: _bytes(sourceFor(length)),
            ),
          ),
        ),
      ).length;

      var lower = 1;
      var upper = 40000;
      while (lower < upper) {
        final middle = (lower + upper + 1) ~/ 2;
        if (encodedLength(middle) <= _maximumResponseBytes) {
          lower = middle;
        } else {
          upper = middle - 1;
        }
      }
      final source = sourceFor(lower);
      final expected = _semantic(
        JsonToolchainAdapter.execute(
          action: JsonToolchainAction.format,
          sourceBytes: _bytes(source),
        ),
      );
      final accepted = await run(_bytes(source), action: 'format');
      expect(accepted.code, 1);
      expect(accepted.response, expected);
      expect(accepted.output.length, encodedLength(lower));
      expect(accepted.output.length, greaterThanOrEqualTo(_maximumResponseBytes - 1));
      _expectEmpty(output);
      expect(encodedLength(lower + 1), greaterThan(_maximumResponseBytes));
      final refused = await run(_bytes(sourceFor(lower + 1)), action: 'format');
      _expectInternal(refused);
      expect(refused.response['message'], contains('64 KiB'));
      expect(refused.output.length, lessThan(200));
      _expectEmpty(output);
    });

    _workerTest('UTF-8 diagnostic overflow is internal even below 64 Ki UTF-16 units', () async {
      final key = '界' * 12000;
      final source = '{"$key":0,"$key":1}';
      final semantic = jsonEncode(
        _semantic(
          JsonToolchainAdapter.execute(
            action: JsonToolchainAction.format,
            sourceBytes: _bytes(source),
          ),
        ),
      );
      expect(semantic.length, lessThan(_maximumResponseBytes));
      expect(utf8.encode(semantic).length, greaterThan(_maximumResponseBytes));
      for (final action in JsonToolchainAction.values) {
        final result = await run(_bytes(source), action: action.name);
        _expectInternal(result);
        expect(utf8.decode(result.output), isNot(contains('界')));
        _expectEmpty(output);
      }
    });

    _workerTest('accepts only the two exact options, once each, in either order', () async {
      final reversed = await run(_bytes('null'), arguments: [
        '--output-dir', output.path, '--action', 'validate',
      ]);
      expect(reversed.code, 0);
      _expectEmpty(output);
      for (final arguments in <List<String>>[
        [],
        ['--help'],
        ['--action', 'validate'],
        ['--output-dir', output.path],
        ['--action', 'run', '--output-dir', output.path],
        ['--action', 'Validate', '--output-dir', output.path],
        ['--action=validate', '--output-dir', output.path],
        ['--action', 'validate', '--output-dir=', output.path],
        ['--action', 'validate', '--output-dir', ''],
        ['--action', 'validate', '--output-dir', '--source'],
        ['--action', 'validate', '--action', 'format'],
        ['--output-dir', output.path, '--output-dir', output.path],
        ['--action', 'validate', '--source', p.join(project.path, 'source.json')],
        ['--action', 'format', '--output-dir', output.path, '--', 'source.json'],
        ['--action', 'format', '--output-dir', output.path, '--action', 'format'],
        ['--action', 'format', '--output-dir', output.path, 'source.json'],
      ]) {
        final result = await run(const [], arguments: arguments);
        _expectInternal(result);
        _expectEmpty(output);
        _expectEmpty(project);
      }
    });

    _workerTest('requires an existing empty directory and never creates parent paths', () async {
      final absent = p.join(root.path, 'missing', 'output');
      final ordinaryFile = File(p.join(root.path, 'not-a-directory'))
        ..writeAsStringSync('preserve');
      for (final path in [absent, ordinaryFile.path]) {
        final result = await run(const [], arguments: [
          '--action', 'format', '--output-dir', path,
        ]);
        _expectInternal(result);
      }
      expect(Directory(p.join(root.path, 'missing')).existsSync(), isFalse);
      expect(ordinaryFile.readAsStringSync(), 'preserve');
      _expectEmpty(output);
    });

    _workerTest('does not overwrite, remove or import an existing artifact or extra file', () async {
      final existing = File(p.join(output.path, _artifactName))
        ..writeAsStringSync('preserve exact existing bytes');
      final extra = File(p.join(output.path, 'unexpected'))
        ..writeAsStringSync('keep');
      for (final action in ['validate', 'format']) {
        final result = await run(const [], action: action);
        _expectInternal(result);
        expect(existing.readAsStringSync(), 'preserve exact existing bytes');
        expect(extra.readAsStringSync(), 'keep');
        expect(output.listSync(), hasLength(2));
      }
    });

    _workerTest('concurrent exclusive publication cannot overwrite the winning file', () async {
      final first = await start(action: 'format');
      final second = await start(action: 'format');
      const firstSource = '{"winner":"first"}';
      const secondSource = '{"winner":"second"}';
      first.process.stdin.add(_bytes(firstSource));
      second.process.stdin.add(_bytes(secondSource));
      await Future.wait([first.process.stdin.flush(), second.process.stdin.flush()]);
      await Future.wait([first.process.stdin.close(), second.process.stdin.close()]);
      final results = await Future.wait([first.finish(), second.finish()]);
      expect(results.map((result) => result.code), unorderedEquals([0, 70]));
      final winner = results.first.code == 0 ? firstSource : secondSource;
      _expectArtifact(output, _bytes(JsonWorkbench.inspect(winner).formatted));
      _expectInternal(results.singleWhere((result) => result.code == 70));
    });

    _workerTest('rejects output links without changing the target', () async {
      final target = File(p.join(root.path, 'target'))..writeAsStringSync('keep');
      final link = Link(p.join(output.path, _artifactName))..createSync(target.path);
      _expectInternal(await run(const [], action: 'format'));
      expect(target.readAsStringSync(), 'keep');
      expect(link.targetSync(), target.path);
      final directoryLink = Link(p.join(root.path, 'output-link'))
        ..createSync(output.path);
      _expectInternal(await run(const [], arguments: [
        '--action', 'validate', '--output-dir', directoryLink.path,
      ]));
      expect(target.readAsStringSync(), 'keep');
    }, skip: Platform.isWindows);

    _workerTest('refuses a non-0600 file before writing any source-derived bytes', () async {
      for (final mask in ['0022', '0777']) {
        final result = await run(
          _bytes('{"secret":"must remain private"}'),
          action: 'format',
          mask: mask,
        );
        _expectInternal(result);
        expect(result.response['message'], contains('0600'));
        _expectEmpty(output);
      }
    }, skip: Platform.isWindows);

    _workerTest('fixed staged worker uses relative trusted imports, not project code', () async {
      final bundle = Directory(p.join(root.path, 'assets', 'worker'))
        ..createSync(recursive: true);
      final originals = <String, List<int>>{};
      for (final path in [
        'toolchain/json_worker.dart',
        'lib/json/json_toolchain_adapter.dart',
        'lib/json/json_workbench.dart',
      ]) {
        final bytes = File(p.join(Directory.current.path, path)).readAsBytesSync();
        originals[path] = bytes;
        final staged = File(p.join(bundle.path, path));
        staged.parent.createSync(recursive: true);
        staged.writeAsBytesSync(bytes);
      }
      File(p.join(project.path, 'json_worker.dart'))
          .writeAsStringSync('This must never execute as trusted worker code.');
      File(p.join(project.path, 'input.txt')).writeAsStringSync('not the source');
      final source = _bytes('{"shared":true}');
      final sourceFile = File(p.join(project.path, 'source.json'))
        ..writeAsBytesSync(source);
      final result = await run(
        source,
        action: 'format',
        entry: p.join(bundle.path, 'toolchain', 'json_worker.dart'),
      );
      expect(result.code, 0);
      _expectArtifact(output, _bytes('{\n  "shared": true\n}'));
      expect(sourceFile.readAsBytesSync(), orderedEquals(source));
      for (final original in originals.entries) {
        expect(
          File(p.join(bundle.path, original.key)).readAsBytesSync(),
          orderedEquals(original.value),
        );
        expect(
          File(p.join(Directory.current.path, original.key)).readAsBytesSync(),
          orderedEquals(original.value),
        );
      }
    });
  });
}

