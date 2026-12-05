import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter/foundation.dart';
import 'package:path/path.dart' as p;
import 'package:qfli_studio_core/services/studio_profile.dart';
import 'package:qfli_studio_core/terminal/shell/command_parser.dart';
import 'package:qfli_studio_core/terminal/shell/sandbox_shell_backend.dart';

import 'json_shared_execution.dart';
import 'json_toolchain_adapter.dart';
import 'json_workbench.dart';

typedef JsonSharedTaskStarter = JsonSharedTask Function({
  required JsonToolchainAction action,
  required Uint8List sourceBytes,
});

class JsonRunner implements ProgramRunner {
  const JsonRunner() : _startShared = null, _usesSharedProduct = null;

  @visibleForTesting
  const JsonRunner.withSharedExecution(
    JsonSharedTaskStarter startShared, {
    Future<bool> Function()? usesSharedProduct,
  }) : _startShared = startShared, _usesSharedProduct = usesSharedProduct;

  final JsonSharedTaskStarter? _startShared;
  final Future<bool> Function()? _usesSharedProduct;

  @override
  Future<ProgramRunResult?> run({
    required String projectPath,
    required String entryFile,
  }) async {
    if (p.extension(entryFile).toLowerCase() != '.json') return null;
    try {
      final root = await Directory(projectPath).resolveSymbolicLinks();
      final resolved = await File(entryFile).resolveSymbolicLinks();
      if (!p.isWithin(root, resolved)) {
        return _result('JSON 校验', '', '文件不在当前项目内', kProgramNotRunExitCode);
      }
      final file = File(resolved);
      if (await file.length() > JsonWorkbench.maximumLength) {
        return _result('JSON 校验', '', '文件超过 2 MiB 校验上限', 1);
      }
      final sourceBytes = await file.readAsBytes();
      if (sourceBytes.length > JsonWorkbench.maximumLength) {
        return _result('JSON 校验', '', '文件超过 2 MiB 校验上限', 1);
      }
      if (_startShared != null ||
          _usesSharedProduct != null ||
          JsonSharedExecution.isSupportedPlatform) {
        return _RouteRun(
          title: 'JSON 校验与预览',
          select: () => _sharedStarter(_startShared, _usesSharedProduct),
          start: (shared) {
            if (shared == null) return _runLocal(sourceBytes);
            return Future.value(_SharedRun(
              shared(
                action: JsonToolchainAction.format,
                sourceBytes: sourceBytes,
              ),
              title: 'JSON 校验与预览',
              output: (result) async => result.formattedText,
            ).result);
          },
        ).result;
      }
      return await _runLocal(sourceBytes);
    } on FileSystemException catch (e) {
      return _result(
        'JSON 校验',
        '',
        '无法读取文件：${e.message}',
        kProgramNotRunExitCode,
      );
    } on JsonSharedException catch (e) {
      return _result('JSON 校验', '', e.message, _sharedExitCode(e));
    } on FormatException catch (e) {
      return _result('JSON 校验', '', e.message, 1);
    }
  }
}

Future<ProgramRunResult> _runLocal(Uint8List sourceBytes) async {
  final String source;
  try {
    source = utf8.decode(sourceBytes);
  } on FormatException catch (error) {
    return _result('JSON 校验', '', '文件不是有效 UTF-8：${error.message}', 1);
  }
  final inspection = await compute(JsonWorkbench.inspect, source);
  return inspection.valid
      ? _result('JSON 校验与预览', inspection.formatted, '', 0)
      : _result('JSON 校验', '', inspection.problems.join('\n'), 1);
}

Future<JsonSharedTaskStarter?> _sharedStarter(
  JsonSharedTaskStarter? injected,
  Future<bool> Function()? resolveRoute,
) async {
  if (injected != null && resolveRoute == null) return injected;
  if (!await (resolveRoute ?? JsonSharedExecution.usesSharedProduct)()) {
    return null;
  }
  return injected ?? JsonSharedExecution.start;
}

int _sharedExitCode(JsonSharedException error) => switch (error.code) {
  'toolchain_unavailable' => kProgramNotRunExitCode,
  'cancelled' => 130,
  'timeout' => 124,
  _ => 1,
};

String _sharedDiagnostic(JsonSharedResult result) => result.problems.isEmpty
    ? result.diagnosticText
    : result.problems
          .map((problem) => JsonProblem(
            problem.message,
            problem.startOffset,
            problem.line,
            problem.column,
          ))
          .join('\n');

/// Expose cancellation before the host finishes identifying the product. No
/// backend exists during selection; after startup its own cleanup still owns
/// cancellation. A late selection may never start either execution path.
class _RouteRun {
  _RouteRun({
    required String title,
    required Future<JsonSharedTaskStarter?> Function() select,
    required Future<ProgramRunResult> Function(JsonSharedTaskStarter?) start,
  }) {
    result = ProgramRunResult(
      title: title,
      stdout: _stdout.stream,
      stderr: _stderr.stream,
      exitCode: _exitCode.future,
      cancel: _cancel,
    );
    _timer = Timer(const Duration(seconds: 5), () {
      _finish(124, 'JSON product route selection timed out.');
    });
    unawaited(_select(select, start));
  }

  final _stdout = StreamController<String>();
  final _stderr = StreamController<String>();
  final _exitCode = Completer<int>();
  late final ProgramRunResult result;
  late final Timer _timer;
  Future<ProgramRunResult>? _pendingRun;
  Future<void>? _cancellation;
  bool _cancelRequested = false;

  Future<void> _cancel() {
    final existing = _cancellation;
    if (existing != null) return existing;
    _cancelRequested = true;
    final pending = _pendingRun;
    if (pending == null) {
      _finish(130);
      return _cancellation = Future<void>.value();
    }
    return _cancellation = _cancelStarted(pending);
  }

  Future<void> _cancelStarted(Future<ProgramRunResult> pending) async {
    final run = await pending;
    final cancel = run.cancel;
    if (cancel != null) {
      await cancel();
    } else {
      // The existing local computation has no stop handle. Its result must
      // settle before confirming cancellation; no output is forwarded.
      await run.exitCode;
    }
  }

  Future<void> _select(
    Future<JsonSharedTaskStarter?> Function() select,
    Future<ProgramRunResult> Function(JsonSharedTaskStarter?) start,
  ) async {
    try {
      final shared = await select();
      if (_exitCode.isCompleted) return;
      _timer.cancel();
      final pending = start(shared);
      _pendingRun = pending;
      final run = await pending;
      await Future.wait<void>([
        _forward(run.stdout, _stdout),
        _forward(run.stderr, _stderr),
      ]);
      final code = await run.exitCode;
      if (_cancelRequested) {
        await _cancellation!;
        _finish(130);
      } else {
        _finish(code);
      }
    } on JsonSharedException catch (error) {
      _finish(_sharedExitCode(error), error.message);
    } on Object catch (error) {
      _finish(1, error is FormatException ? error.message : '$error');
    }
  }

  Future<void> _forward(
    Stream<String> input,
    StreamController<String> output,
  ) async {
    await for (final line in input) {
      if (!_cancelRequested) output.add(line);
    }
  }

  void _finish(int code, [String error = '']) {
    if (_exitCode.isCompleted) return;
    _timer.cancel();
    if (!_cancelRequested) _addLines(_stderr, error);
    unawaited(_stdout.close());
    unawaited(_stderr.close());
    _exitCode.complete(code);
  }
}

/// Attach the task result before returning streams so cancellation can reach
/// preparation, execution and cleanup without waiting for semantic output.
class _SharedRun {
  _SharedRun(
    this._task, {
    required String title,
    required Future<String> Function(JsonSharedResult) output,
  }) {
    result = ProgramRunResult(
      title: title,
      stdout: _stdout.stream,
      stderr: _stderr.stream,
      exitCode: _exitCode.future,
      cancel: _cancel,
    );
    unawaited(_receive(output));
  }

  final JsonSharedTask _task;
  final _stdout = StreamController<String>();
  final _stderr = StreamController<String>();
  final _exitCode = Completer<int>();
  late final ProgramRunResult result;
  bool _cancelRequested = false;

  Future<void> _cancel() {
    _cancelRequested = true;
    return _task.cancel();
  }

  Future<void> _receive(
    Future<String> Function(JsonSharedResult) output,
  ) async {
    var code = 1;
    try {
      final response = await _task.result;
      if (_cancelRequested) {
        code = 130;
      } else if (!response.succeeded) {
        _addLines(_stderr, _sharedDiagnostic(response));
      } else {
        final text = await output(response);
        if (_cancelRequested) {
          code = 130;
        } else {
          _addLines(_stdout, text);
          code = 0;
        }
      }
    } on JsonSharedException catch (error) {
      code = _sharedExitCode(error);
      if (!_cancelRequested) _addLines(_stderr, error.message);
    } on Object catch (error) {
      if (!_cancelRequested) {
        _addLines(
          _stderr,
          error is FormatException ? error.message : '$error',
        );
      }
    } finally {
      // Closing a single-subscription stream waits for its listener. The exit
      // future must also work for callers that read it before the streams.
      unawaited(_stdout.close());
      unawaited(_stderr.close());
      _exitCode.complete(code);
    }
  }
}

void _addLines(StreamController<String> controller, String text) {
  if (text.isEmpty) return;
  for (final line in const LineSplitter().convert(text)) {
    controller.add(line);
  }
}

ProgramRunResult _result(String title, String output, String error, int code) =>
    ProgramRunResult(
      title: title,
      stdout: Stream.fromIterable(
        output.isEmpty
            ? const <String>[]
            : const LineSplitter().convert(output),
      ),
      stderr: Stream.fromIterable(
        error.isEmpty ? const <String>[] : const LineSplitter().convert(error),
      ),
      exitCode: Future.value(code),
    );

/// Read-only commands: mutations remain explicit through the editor Save action.
Future<bool> jsonTerminalCommand(
  SandboxShellBackend backend,
  String command,
) => _jsonTerminalCommand(backend, command);

@visibleForTesting
Future<bool> jsonTerminalCommandWithSharedExecution(
  SandboxShellBackend backend,
  String command, {
  required JsonSharedTaskStarter startShared,
  Future<bool> Function()? usesSharedProduct,
}) => _jsonTerminalCommand(
  backend,
  command,
  startShared: startShared,
  usesSharedProduct: usesSharedProduct,
);

Future<bool> _jsonTerminalCommand(
  SandboxShellBackend backend,
  String command, {
  JsonSharedTaskStarter? startShared,
  Future<bool> Function()? usesSharedProduct,
}) async {
  final parsed = CommandParser.tokenize(
    command,
    escapePolicy: EscapePolicy.backslashLiteral,
  );
  if (!parsed.ok ||
      parsed.tokens.isEmpty ||
      parsed.tokens.first.text != 'json') {
    return false;
  }
  final args = parsed.tokens.skip(1).map((t) => t.text).toList();
  const usage =
      'json check|format|minify|sort|stats <文件>\njson get <文件> <JSON Pointer>\n仅在本机读取文件；输出不会覆盖源文件。';
  var output = '', error = '';
  var code = 0;
  try {
    if (args.isEmpty || args.first == '--help' || args.first == 'help') {
      output = usage;
    } else {
      final operation = args.first;
      if (!const {
            'check',
            'format',
            'minify',
            'sort',
            'stats',
            'get',
          }.contains(operation) ||
          args.length != (operation == 'get' ? 3 : 2)) {
        throw const FormatException(usage);
      }
      final path = backend.resolveSandboxPath(args[1]);
      final resolved = await File(path).resolveSymbolicLinks();
      final realRoot = await Directory(
        backend.sandboxRoot,
      ).resolveSymbolicLinks();
      if (!p.isWithin(realRoot, resolved)) {
        throw const FormatException('文件链接不能越出沙盒');
      }
      final file = File(resolved);
      if (await file.length() > JsonWorkbench.maximumLength) {
        throw const FormatException('文件超过 2 MiB 上限');
      }
      if ((operation == 'check' || operation == 'format') &&
          (startShared != null ||
              usesSharedProduct != null ||
              JsonSharedExecution.isSupportedPlatform)) {
        final sourceBytes = await file.readAsBytes();
        if (sourceBytes.length > JsonWorkbench.maximumLength) {
          throw const FormatException('文件超过 2 MiB 上限');
        }
        final run = _RouteRun(
          title: 'JSON',
          select: () => _sharedStarter(startShared, usesSharedProduct),
          start: (shared) {
            if (shared == null) {
              return _terminalLocal(sourceBytes, operation);
            }
            return Future.value(_SharedRun(
              shared(
                action: operation == 'check'
                    ? JsonToolchainAction.validate
                    : JsonToolchainAction.format,
                sourceBytes: sourceBytes,
              ),
              title: 'JSON',
              output: (result) async {
                if (operation == 'format') return result.formattedText;
                // This count is editor metadata only. Shared execution is
                // the sole authority for validation success.
                final inspection = await compute(
                  JsonWorkbench.inspect,
                  utf8.decode(sourceBytes, allowMalformed: false),
                );
                return 'JSON 有效：${inspection.nodes.length} 个节点';
              },
            ).result);
          },
        ).result;
        await backend.runStreams(
          title: run.title,
          stdout: run.stdout,
          stderr: run.stderr,
          exitCode: run.exitCode,
          cancel: run.cancel,
        );
        return true;
      }
      final source = await file.readAsString();
      final inspection = await compute(JsonWorkbench.inspect, source);
      if (!inspection.valid) {
        throw FormatException(inspection.problems.join('\n'));
      }
      output = switch (operation) {
        'check' => 'JSON 有效：${inspection.nodes.length} 个节点',
        'format' => inspection.formatted,
        'minify' => jsonEncode(inspection.value),
        'sort' => JsonWorkbench.pretty(
          JsonWorkbench.sortKeys(inspection.value),
        ),
        'get' => JsonWorkbench.pretty(
          JsonWorkbench.select(inspection.value, args[2]),
        ),
        _ => JsonWorkbench.pretty({
          'nodes': inspection.nodes.length,
          'characters': source.length,
          'rootType': JsonWorkbench.typeOf(inspection.value),
        }),
      };
    }
  } on JsonSharedException catch (e) {
    error = e.message;
    code = _sharedExitCode(e);
  } on FormatException catch (e) {
    error = e.message;
    code = 1;
  } on FileSystemException catch (e) {
    error = '无法读取文件：${e.message}';
    code = 1;
  } on SandboxEscapeException {
    error = '不能越出沙盒目录';
    code = 1;
  }
  await backend.runStreams(
    title: 'JSON',
    stdout: _result('', output, '', 0).stdout,
    stderr: _result('', '', error, 0).stderr,
    exitCode: Future.value(code),
  );
  return true;
}

Future<ProgramRunResult> _terminalLocal(
  Uint8List sourceBytes,
  String operation,
) async {
  final inspection = await compute(
    JsonWorkbench.inspect,
    utf8.decode(sourceBytes, allowMalformed: false),
  );
  if (!inspection.valid) {
    throw FormatException(inspection.problems.join('\n'));
  }
  return _result(
    'JSON',
    operation == 'format'
        ? inspection.formatted
        : 'JSON 有效：${inspection.nodes.length} 个节点',
    '',
    0,
  );
}
