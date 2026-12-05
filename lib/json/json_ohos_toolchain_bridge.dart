import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:isolate';
import 'dart:typed_data';

import 'package:flutter/services.dart';

import 'json_ohos_toolchain_archive.dart';
import 'json_toolchain_adapter.dart';

/// JSON's private native receiver channel. This is not Core's requester channel.
abstract final class JsonOhosToolchainBridge {
  static const channelName = 'qfli_json/ohos_toolchain_receiver';
  static const _channel = MethodChannel(channelName);
  static bool _installed = false;
  static JsonOhosToolchainTask? _active;
  static String? _activeKey;
  static String? _finishedKey;

  /// Install before runApp. A normal JSON window has no native receiver host.
  static Future<void> install() async {
    if (Platform.operatingSystem != 'ohos' || _installed) return;
    _installed = true;
    _channel.setMethodCallHandler(_handle);
    try {
      await _channel.invokeMethod<void>('ready');
    } on MissingPluginException {
      // Only InteropAbility installs the other endpoint. Ordinary app startup
      // still registers the Dart endpoint before a later receiver is attached.
    }
  }

  static Future<Object?> _handle(MethodCall call) async {
    final arguments = call.arguments;
    if (arguments is! Map) {
      throw PlatformException(code: 'BAD_REQUEST');
    }
    final key = _bindingKey(arguments);
    if (call.method == 'cancel') {
      final task = _active;
      if (task != null && _activeKey == key) {
        await task.cancel();
        return {'runtimeStopped': true, 'resourcesReleased': true};
      }
      final stopped = task == null && _finishedKey == key;
      return {'runtimeStopped': stopped, 'resourcesReleased': stopped};
    }
    if (call.method != 'inspectArchive' && call.method != 'execute') {
      throw MissingPluginException('Unknown JSON receiver method.');
    }
    if (_active != null) throw PlatformException(code: 'BUSY');
    final bytes = arguments['bytes'];
    if (bytes is! Uint8List) throw PlatformException(code: 'BAD_REQUEST');
    final JsonOhosToolchainTask task;
    if (call.method == 'inspectArchive') {
      if (bytes.length > JsonOhosToolchainArchive.maximumArchiveBytes) {
        throw PlatformException(code: 'PAYLOAD_TOO_LARGE');
      }
      task = JsonOhosToolchainTask.inspectArchive(bytes);
    } else {
      final action = switch (arguments['action']) {
        'validate' => JsonToolchainAction.validate,
        'format' => JsonToolchainAction.format,
        _ => throw PlatformException(code: 'BAD_REQUEST'),
      };
      if (bytes.length > JsonOhosToolchainArchive.maximumDecodedBytes) {
        throw PlatformException(code: 'PAYLOAD_TOO_LARGE');
      }
      task = JsonOhosToolchainTask.execute(action, bytes);
    }
    _finishedKey = null;
    _activeKey = key;
    _active = task;
    try {
      return await task.result;
    } finally {
      if (identical(_active, task)) {
        _active = null;
        _activeKey = null;
        _finishedKey = key;
      }
    }
  }

  static String _bindingKey(Map arguments) {
    final session = arguments['sessionId'];
    final token = arguments['sessionToken'];
    final generation = arguments['generation'];
    if (session is! String ||
        !RegExp(r'^[0-9a-f]{32}$').hasMatch(session) ||
        token is! String ||
        !RegExp(r'^[0-9a-f]{64}$').hasMatch(token) ||
        generation is! int ||
        generation < 1 ||
        generation > 9007199254740991) {
      throw PlatformException(code: 'BAD_REQUEST');
    }
    return '$session/$token/$generation';
  }
}

/// One finite worker. Both result and cancel settle after actual isolate exit
/// and after all receive ports/subscriptions have been released.
class JsonOhosToolchainTask {
  JsonOhosToolchainTask.execute(
    JsonToolchainAction action,
    Uint8List source,
  ) : this._({
        'operation': 'execute',
        'action': action.name,
        'bytes': Uint8List.fromList(source),
      });

  JsonOhosToolchainTask.inspectArchive(Uint8List bytes)
    : this._({
        'operation': 'inspectArchive',
        'bytes': Uint8List.fromList(bytes),
      });

  JsonOhosToolchainTask._(Map<String, Object> request) {
    _resultSubscription = _messages.listen((Object? message) {
      if (!_reply.isCompleted) _reply.complete(message);
    });
    _exitSubscription = _exits.listen((Object? message) {
      if (!_exited.isCompleted) _exited.complete();
    });
    _errorSubscription = _errors.listen((Object? message) {
      if (!_reply.isCompleted) _reply.complete(null);
    });
    result = _run();
    unawaited(_spawn(request));
  }

  final _messages = ReceivePort();
  final _exits = ReceivePort();
  final _errors = ReceivePort();
  final _reply = Completer<Object?>();
  final _spawned = Completer<void>();
  final _exited = Completer<void>();
  final _cancelled = Completer<void>();
  late final StreamSubscription<Object?> _resultSubscription;
  late final StreamSubscription<Object?> _exitSubscription;
  late final StreamSubscription<Object?> _errorSubscription;
  late final Future<Object?> result;
  Isolate? _isolate;
  bool _spawnFailed = false;
  Future<void>? _cleanup;
  Future<void>? _cancellation;

  Future<void> _spawn(Map<String, Object> request) async {
    try {
      _isolate = await Isolate.spawn(
        _runJsonOhosOperation,
        (_messages.sendPort, request),
        onExit: _exits.sendPort,
        onError: _errors.sendPort,
        errorsAreFatal: true,
      );
      if (_cancelled.isCompleted) _isolate!.kill(priority: Isolate.immediate);
    } on Object {
      _spawnFailed = true;
      if (!_reply.isCompleted) _reply.complete(null);
      if (!_exited.isCompleted) _exited.complete();
    } finally {
      _spawned.complete();
    }
  }

  Future<Object?> _run() async {
    await _spawned.future;
    final reply = await Future.any<Object?>([
      _reply.future,
      _cancelled.future.then<Object?>((_) => null),
    ]);
    await _exited.future;
    await _close();
    if (_cancelled.isCompleted) throw PlatformException(code: 'CANCELLED');
    if (_spawnFailed || reply == null) {
      throw PlatformException(code: 'WORKER_FAILED');
    }
    if (reply is Map && reply['error'] == true) {
      throw PlatformException(code: 'INVALID_PAYLOAD');
    }
    return reply;
  }

  Future<void> cancel() => _cancellation ??= _cancel();

  Future<void> _cancel() async {
    if (!_cancelled.isCompleted) _cancelled.complete();
    await _spawned.future;
    if (!_exited.isCompleted) _isolate?.kill(priority: Isolate.immediate);
    await _exited.future;
    await _close();
  }

  Future<void> _close() => _cleanup ??= _closePorts();

  Future<void> _closePorts() async {
    await _resultSubscription.cancel();
    await _exitSubscription.cancel();
    await _errorSubscription.cancel();
    _messages.close();
    _exits.close();
    _errors.close();
  }
}

void _runJsonOhosOperation((SendPort, Map<String, Object>) message) {
  final request = message.$2;
  Object reply;
  try {
    final bytes = request['bytes']! as Uint8List;
    if (request['operation'] == 'inspectArchive') {
      reply = JsonOhosToolchainArchive.decode(bytes);
    } else {
      final action = request['action'] == 'validate'
          ? JsonToolchainAction.validate
          : JsonToolchainAction.format;
      final result = JsonToolchainAdapter.execute(
        action: action,
        sourceBytes: bytes,
      );
      final diagnostics = Uint8List.fromList(
        utf8.encode(
          jsonEncode({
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
          }),
        ),
      );
      if (diagnostics.length > 65536) {
        throw const FormatException('Semantic response exceeds its byte limit.');
      }
      reply = <String, Object>{
        'exitCode': switch (result.failure) {
          null => 0,
          JsonToolchainFailure.invalidJson => 1,
          JsonToolchainFailure.invalidUtf8 => 2,
          JsonToolchainFailure.inputTooLarge => 3,
          JsonToolchainFailure.outputTooLarge => 4,
        },
        'text': result.message ?? 'JSON is valid.',
        'diagnostics': diagnostics,
        if (result.formattedBytes case final formatted?)
          'formatted': Uint8List.fromList(formatted),
      };
    }
  } on Object {
    // Never send input, private paths or a stack trace across this channel.
    reply = <String, Object>{'error': true};
  }
  Isolate.exit(message.$1, reply);
}
