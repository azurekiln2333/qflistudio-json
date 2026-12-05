import 'dart:async';
import 'dart:convert';
import 'dart:ffi' show Abi;
import 'dart:io';
import 'dart:math';
import 'dart:typed_data';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

import 'json_toolchain_adapter.dart';

/// Product execution through the installed shared Android worker.
/// Incremental editor diagnostics keep their own parser and never satisfy this
/// execution request. Native failures do not fall back to that parser.
abstract final class JsonSharedExecution {
  static bool get isSupportedPlatform => Platform.isAndroid;
  static const _channel = MethodChannel('qfli_json/shared_worker');

  static Future<bool> usesSharedProduct() async {
    if (!isSupportedPlatform) return false;
    return resolveAndroidProductRoute(Abi.current());
  }

  // The host checks the VM's process ABI against the actual installed library.
  @visibleForTesting
  static Future<bool> resolveAndroidProductRoute(Abi abi) async {
    final processAbi = switch (abi) {
      Abi.androidArm => 'armeabi-v7a',
      Abi.androidArm64 => 'arm64-v8a',
      Abi.androidX64 => 'x86_64',
      _ => throw const JsonSharedException(
        'abi_unsupported',
        'Unsupported Android process ABI.',
      ),
    };
    try {
      final route = await _channel.invokeMethod<Object?>(
        'resolveProductRoute',
        {'processAbi': processAbi},
      ).timeout(
        const Duration(seconds: 5),
        onTimeout: () => throw const JsonSharedException(
          'timeout',
          'JSON product route selection timed out.',
        ),
      );
      return switch (route) {
        'legacy-product' => false,
        'shared-product' => true,
        _ => throw const JsonSharedException(
          'protocol_error',
          'The Android host returned an invalid JSON product route.',
        ),
      };
    } on MissingPluginException {
      throw const JsonSharedException(
        'toolchain_unavailable',
        'The Android JSON product host is not installed.',
      );
    } on PlatformException catch (error) {
      throw JsonSharedException(
        error.code,
        error.message ?? 'Could not verify the Android JSON product ABI.',
      );
    }
  }

  static JsonSharedTask start({
    required JsonToolchainAction action,
    required Uint8List sourceBytes,
    Duration timeout = const Duration(seconds: 5),
  }) {
    if (!isSupportedPlatform) {
      throw const JsonSharedException(
        'toolchain_unavailable',
        'Shared JSON execution requires Android.',
      );
    }
    return JsonSharedTask.withChannel(
      action: action,
      sourceBytes: sourceBytes,
      timeout: timeout,
      channel: _channel,
    );
  }
}

class JsonSharedException extends FormatException {
  const JsonSharedException(this.code, String message) : super(message);
  final String code;
}

class JsonSharedResult {
  JsonSharedResult._({
    required this.valid,
    required this.failure,
    required this.message,
    required List<JsonToolchainProblem> problems,
    required List<int>? formattedBytes,
  }) : problems = List.unmodifiable(problems),
       formattedBytes = formattedBytes == null
           ? null
           : List<int>.unmodifiable(formattedBytes);

  final bool? valid;
  final JsonToolchainFailure? failure;
  final String? message;
  final List<JsonToolchainProblem> problems;
  final List<int>? formattedBytes;
  bool get succeeded => valid == true && failure == null;

  String get diagnosticText => problems.isEmpty
      ? message ?? 'JSON execution failed.'
      : problems.map((problem) =>
          '${problem.line}:${problem.column}: ${problem.message}').join('\n');

  String get formattedText {
    final bytes = formattedBytes;
    if (!succeeded || bytes == null) {
      throw JsonSharedException(failure?.name ?? 'internal', diagnosticText);
    }
    return utf8.decode(bytes, allowMalformed: false);
  }
}

class JsonSharedTask {
  @visibleForTesting
  JsonSharedTask.withChannel({
    required JsonToolchainAction action,
    required Uint8List sourceBytes,
    required MethodChannel channel,
    Duration timeout = const Duration(seconds: 5),
  }) : _action = action, _channel = channel {
    if (sourceBytes.length > JsonToolchainAdapter.maximumInputBytes) {
      throw const JsonSharedException(
        'payload_too_large', 'Input exceeds the 2 MiB UTF-8 byte limit.',
      );
    }
    if (timeout.inMilliseconds < 1000 || timeout.inMilliseconds > 120000) {
      throw const JsonSharedException('bad_request', 'Invalid execution deadline.');
    }
    final random = Random.secure();
    _id = List.generate(16, (_) => random.nextInt(256))
        .map((byte) => byte.toRadixString(16).padLeft(2, '0')).join();
    // invokeMethod sends execute before callers can send cancel on this channel.
    // The host keeps the session registered through preparation and cleanup.
    _execution = _channel.invokeMethod<Object?>('execute', {
      'id': _id,
      'action': action.name,
      'source': Uint8List.fromList(sourceBytes),
      'timeoutMs': timeout.inMilliseconds,
    });
    unawaited(_receive());
  }

  final JsonToolchainAction _action;
  final MethodChannel _channel;
  final _completion = Completer<JsonSharedResult>();
  late final String _id;
  late final Future<Object?> _execution;
  Future<void>? _cancellation;
  bool _cancelRequested = false;
  bool _nativeSettled = false;
  bool _nativeCleanupKnown = false;

  Future<JsonSharedResult> get result => _completion.future;

  Future<void> _receive() async {
    JsonSharedResult? response;
    Object? error;
    try {
      final value = await _execution;
      _nativeCleanupKnown = true;
      response = _decodeResult(value, _action);
    } on MissingPluginException {
      _nativeCleanupKnown = true;
      error = const JsonSharedException(
        'toolchain_unavailable', 'The shared JSON worker is not installed.',
      );
    } on PlatformException catch (failure) {
      _nativeCleanupKnown = failure.code != 'stop_unconfirmed';
      error = JsonSharedException(
        failure.code, failure.message ?? 'Shared JSON execution failed.',
      );
    } on Object catch (failure) {
      error = failure;
    }
    _nativeSettled = true;
    if (_cancelRequested || _completion.isCompleted) return;
    if (error != null) {
      _completion.completeError(error);
    } else {
      _completion.complete(response!);
    }
  }

  /// Completes after the host confirms cleanup, not merely after signalling.
  Future<void> cancel() {
    final previous = _cancellation;
    if (previous != null) return previous;
    _cancelRequested = true;
    return _cancellation = _cancel();
  }

  Future<void> _cancel() async {
    try {
      if (!_nativeSettled) {
        final value = await _channel.invokeMethod<Object?>('cancel', {'id': _id});
        final reply = _map(value, const {'confirmedStop', 'reason'});
        if (reply['confirmedStop'] is! bool || reply['reason'] is! String) {
          _invalid();
        }
        if (reply['confirmedStop'] == true
            ? reply['reason'] != 'cancelled'
            : reply['reason'] != 'session_not_active' &&
                reply['reason'] != 'stop_unconfirmed') {
          _invalid();
        }
        if (reply['reason'] == 'stop_unconfirmed') {
          throw const JsonSharedException(
            'stop_unconfirmed', 'JSON worker cleanup was not confirmed.',
          );
        }
        if (reply['confirmedStop'] != true) {
          // Natural completion can win before the cancel message reaches the
          // host. Only the original execute reply proves that cleanup finished.
          if (reply['reason'] == 'session_not_active') {
            try { await _execution; } on Object { /* _receive owns the result. */ }
            await Future<void>.value();
          }
          if (!_nativeSettled || !_nativeCleanupKnown) {
            throw const JsonSharedException(
              'stop_unconfirmed', 'JSON worker cleanup was not confirmed.',
            );
          }
        }
      } else if (!_nativeCleanupKnown) {
        throw const JsonSharedException(
          'stop_unconfirmed', 'JSON worker cleanup was not confirmed.',
        );
      }
      if (!_completion.isCompleted) {
        _completion.completeError(
          const JsonSharedException('cancelled', 'Operation cancelled.'),
        );
      }
    } on Object catch (error) {
      final failure = error is PlatformException
          ? JsonSharedException(
              error.code, error.message ?? 'JSON worker cancellation failed.',
            )
          : error;
      if (!_completion.isCompleted) _completion.completeError(failure);
      throw failure;
    }
  }
}

Map<Object?, Object?> _map(Object? value, Set<String> keys) {
  if (value is! Map || value.length != keys.length ||
      !value.keys.every(keys.contains)) _invalid();
  return value.cast<Object?, Object?>();
}

Never _invalid() => throw const JsonSharedException(
  'protocol_error', 'The shared JSON worker returned invalid data.',
);

// Semantic text may contain NUL. It must still consist of Unicode scalars,
// unlike paths and identity tokens which have separate restrictions.
void _semanticString(String value) {
  if (value.length > 64 * 1024) _invalid();
  for (var index = 0; index < value.length; index++) {
    final unit = value.codeUnitAt(index);
    if (unit >= 0xd800 && unit <= 0xdbff) {
      if (++index >= value.length) _invalid();
      final low = value.codeUnitAt(index);
      if (low < 0xdc00 || low > 0xdfff) _invalid();
    } else if (unit >= 0xdc00 && unit <= 0xdfff) {
      _invalid();
    }
  }
}

JsonSharedResult _decodeResult(Object? value, JsonToolchainAction action) {
  final data = _map(value, const {
    'valid', 'failure', 'message', 'problems', 'formattedBytes',
  });
  final valid = data['valid'];
  final message = data['message'];
  if (valid != null && valid is! bool || message != null && message is! String) {
    _invalid();
  }
  if (message is String) _semanticString(message);
  final JsonToolchainFailure? failure;
  switch (data['failure']) {
    case null: failure = null;
    case 'invalidJson': failure = JsonToolchainFailure.invalidJson;
    case 'invalidUtf8': failure = JsonToolchainFailure.invalidUtf8;
    case 'inputTooLarge': failure = JsonToolchainFailure.inputTooLarge;
    case 'outputTooLarge': failure = JsonToolchainFailure.outputTooLarge;
    default: _invalid();
  }
  if (action == JsonToolchainAction.validate &&
      failure == JsonToolchainFailure.outputTooLarge) _invalid();
  if (failure == null || failure == JsonToolchainFailure.outputTooLarge) {
    if (valid != true) _invalid();
  } else if (failure == JsonToolchainFailure.invalidJson) {
    if (valid != false) _invalid();
  } else if (valid != null) {
    _invalid();
  }
  if (failure == null ? message != null : message is! String || message.isEmpty) {
    _invalid();
  }
  final rawProblems = data['problems'];
  if (rawProblems is! List || rawProblems.length > 50000) _invalid();
  if (failure == JsonToolchainFailure.invalidJson
      ? rawProblems.isEmpty : rawProblems.isNotEmpty) _invalid();
  final problems = <JsonToolchainProblem>[];
  for (final entry in rawProblems) {
    final problem = _map(entry, const {
      'message', 'startOffset', 'endOffset', 'line', 'column',
    });
    final start = problem['startOffset'], end = problem['endOffset'];
    final line = problem['line'], column = problem['column'];
    if (problem['message'] is! String || start is! int || end is! int ||
        line is! int || column is! int || start < 0 ||
        end < start || end > start + 1 || end > 2 * 1024 * 1024 ||
        line < 1 || column < 1 || line > 2 * 1024 * 1024 + 1 ||
        column > 2 * 1024 * 1024 + 1) _invalid();
    _semanticString(problem['message']! as String);
    problems.add(JsonToolchainProblem(
      message: problem['message']! as String,
      startOffset: start, endOffset: end, line: line, column: column,
    ));
  }
  // Match the private worker's serialized semantic budget, excluding the
  // separately transported complete formatted artifact. JSON escaping counts.
  final semantic = <String, Object?>{
    'valid': valid,
    'failure': data['failure'],
    'message': message,
    'problems': rawProblems,
  };
  if (utf8.encode(jsonEncode(semantic)).length > 64 * 1024) _invalid();
  final rawBytes = data['formattedBytes'];
  List<int>? bytes;
  if (action == JsonToolchainAction.format && failure == null) {
    if (rawBytes is! Uint8List || rawBytes.isEmpty ||
        rawBytes.length > 12 * 1024 * 1024) _invalid();
    try { utf8.decode(rawBytes, allowMalformed: false); }
    on FormatException { _invalid(); }
    bytes = rawBytes;
  } else if (rawBytes != null) {
    _invalid();
  }
  return JsonSharedResult._(
    valid: valid as bool?, failure: failure, message: message as String?,
    problems: problems, formattedBytes: bytes,
  );
}
