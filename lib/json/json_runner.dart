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
  const JsonRunner() : _startShared = null;

  @visibleForTesting
  const JsonRunner.withSharedExecution(JsonSharedTaskStarter startShared)
    : _startShared = startShared;

  final JsonSharedTaskStarter? _startShared;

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
      final startShared = _sharedStarter(_startShared);
      if (startShared != null) {
        final task = startShared(
          action: JsonToolchainAction.format,
          sourceBytes: sourceBytes,
        );
        return _SharedRun(
          task,
          title: 'JSON 校验与预览',
          output: (result) async => result.formattedText,
        ).result;
      }
      final String source;
      try {
        source = utf8.decode(sourceBytes);
      } on FormatException catch (e) {
        return _result('JSON 校验', '', '文件不是有效 UTF-8：${e.message}', 1);
      }
      final inspection = await compute(JsonWorkbench.inspect, source);
      return inspection.valid
          ? _result('JSON 校验与预览', inspection.formatted, '', 0)
          : _result('JSON 校验', '', inspection.problems.join('\n'), 1);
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

JsonSharedTaskStarter? _sharedStarter(JsonSharedTaskStarter? injected) {
  if (injected != null) return injected;
  if (!JsonSharedExecution.isSupportedPlatform) return null;
  return JsonSharedExecution.start;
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
}) => _jsonTerminalCommand(backend, command, startShared: startShared);

Future<bool> _jsonTerminalCommand(
  SandboxShellBackend backend,
  String command, {
  JsonSharedTaskStarter? startShared,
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
      final shared = _sharedStarter(startShared);
      if (shared != null && (operation == 'check' || operation == 'format')) {
        final sourceBytes = await file.readAsBytes();
        if (sourceBytes.length > JsonWorkbench.maximumLength) {
          throw const FormatException('文件超过 2 MiB 上限');
        }
        final task = shared(
          action: operation == 'check'
              ? JsonToolchainAction.validate
              : JsonToolchainAction.format,
          sourceBytes: sourceBytes,
        );
        final run = _SharedRun(
          task,
          title: 'JSON',
          output: (result) async {
            if (operation == 'format') return result.formattedText;
            // Preserve the existing count as editor metadata only. Shared
            // execution above is the sole authority for validation success.
            final inspection = await compute(
              JsonWorkbench.inspect,
              utf8.decode(sourceBytes, allowMalformed: false),
            );
            return 'JSON 有效：${inspection.nodes.length} 个节点';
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
