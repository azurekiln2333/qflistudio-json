import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import '../lib/json/json_toolchain_adapter.dart';

// Private worker protocol, not the public qfli-toolchain JSONL protocol.
// The native caller supplies a fresh, existing, private output directory and
// sets umask(0077) in the VM child. It owns source access and process lifetime.
const _maximumResponseBytes = 64 * 1024;
const _artifactName = 'formatted-document.json';

Future<void> main(List<String> arguments) async {
  _Reply reply;
  try {
    reply = await _execute(arguments);
  } on _WorkerFailure catch (error) {
    reply = _internal(error.message);
  } catch (_) {
    // Never leak paths, input, exception text or a stack into either stream.
    reply = _internal('JSON worker failed.');
  }

  exitCode = reply.code;
  try {
    // No LF: exactly one complete private JSON object, never document output.
    stdout.add(reply.bytes);
    await stdout.flush();
  } catch (_) {
    // A broken protocol pipe cannot be repaired by emitting a second object.
    exitCode = 70;
  }
}

Future<_Reply> _execute(List<String> arguments) async {
  final options = _Options.parse(arguments);
  final output = Directory(options.outputDirectory);
  if (FileSystemEntity.typeSync(output.path, followLinks: false) !=
          FileSystemEntityType.directory ||
      output.listSync(followLinks: false).isNotEmpty) {
    throw const _WorkerFailure(
      'Output directory must be an existing empty directory.',
    );
  }

  final input = BytesBuilder(copy: false);
  var inputTooLarge = false;
  await for (final chunk in stdin) {
    if (inputTooLarge) continue;
    if (chunk.length > JsonToolchainAdapter.maximumInputBytes - input.length) {
      inputTooLarge = true;
      input.clear();
    } else {
      input.add(chunk);
    }
  }
  // Consume through EOF, retaining at most the product byte budget. Overflow
  // wins over decoding/parsing, including when earlier bytes are malformed.
  if (inputTooLarge) {
    return _Reply(
      3,
      _encode(
        valid: null,
        failure: 'inputTooLarge',
        message: 'Input exceeds the 2 MiB UTF-8 byte limit.',
        problems: const [],
      ),
    );
  }

  final result = JsonToolchainAdapter.execute(
    action: options.action,
    sourceBytes: input.takeBytes(),
  );
  final bytes = _encode(
    valid: result.valid,
    failure: result.failure?.name,
    message: result.message,
    problems: [
      for (final problem in result.problems)
        {
          'message': problem.message,
          'startOffset': problem.startOffset,
          'endOffset': problem.endOffset,
          'line': problem.line,
          'column': problem.column,
        },
    ],
  );
  // Check the entire UTF-8 object before creating any artifact. A large
  // diagnostic is an internal protocol failure, not truncated invalid JSON.
  if (bytes.length > _maximumResponseBytes) {
    throw const _WorkerFailure(
      'Semantic response exceeds the 64 KiB UTF-8 byte limit.',
    );
  }

  if (options.action == JsonToolchainAction.format && result.succeeded) {
    final formatted = result.formattedBytes;
    if (formatted == null) {
      throw const _WorkerFailure('Formatter returned no complete document.');
    }
    _writeArtifact(output, formatted);
  }
  return _Reply(
    switch (result.failure) {
      null => 0,
      JsonToolchainFailure.invalidJson => 1,
      JsonToolchainFailure.invalidUtf8 => 2,
      JsonToolchainFailure.inputTooLarge => 3,
      JsonToolchainFailure.outputTooLarge => 4,
    },
    bytes,
  );
}

void _writeArtifact(Directory output, List<int> bytes) {
  final file = File.fromUri(output.absolute.uri.resolve(_artifactName));
  var created = false;
  try {
    // Never overwrite any entry, including a dangling symbolic link. The
    // caller owns this directory exclusively until it reopens the result.
    file.createSync(exclusive: true);
    created = true;
    // Dart has no mode argument on create. Refuse permissive inherited umasks
    // before writing source-derived bytes. Windows uses the caller's ACL.
    if (!Platform.isWindows && (file.statSync().mode & 0x1ff) != 0x180) {
      throw const _WorkerFailure('Output creation requires a private 0600 file.');
    }
    final handle = file.openSync(mode: FileMode.writeOnly);
    try {
      handle.writeFromSync(bytes);
      handle.flushSync();
    } finally {
      handle.closeSync();
    }
  } catch (_) {
    if (created) {
      try {
        // Only the file created by this invocation is eligible for cleanup.
        file.deleteSync();
      } catch (_) {
        // The caller discards failed private output directories, never imports.
      }
    }
    rethrow;
  }
}

List<int> _encode({
  required bool? valid,
  required String? failure,
  required String? message,
  required List<Map<String, Object?>> problems,
}) => utf8.encode(
  jsonEncode({
    'valid': valid,
    'failure': failure,
    'message': message,
    'problems': problems,
  }),
);

_Reply _internal(String message) => _Reply(
  70,
  _encode(valid: null, failure: 'internal', message: message, problems: const []),
);

class _Reply {
  const _Reply(this.code, this.bytes);

  final int code;
  final List<int> bytes;
}

class _Options {
  const _Options(this.action, this.outputDirectory);

  final JsonToolchainAction action;
  final String outputDirectory;

  static _Options parse(List<String> arguments) {
    if (arguments.length != 4) {
      throw const _WorkerFailure('Invalid worker arguments.');
    }
    JsonToolchainAction? action;
    String? outputDirectory;
    for (var index = 0; index < arguments.length; index += 2) {
      final name = arguments[index];
      final value = arguments[index + 1];
      if (name == '--action' && action == null) {
        action = switch (value) {
          'validate' => JsonToolchainAction.validate,
          'format' => JsonToolchainAction.format,
          _ => throw const _WorkerFailure('Invalid worker arguments.'),
        };
      } else if (name == '--output-dir' && outputDirectory == null) {
        if (value.isEmpty || value.contains('\u0000') || value.startsWith('--')) {
          throw const _WorkerFailure('Invalid worker arguments.');
        }
        outputDirectory = value;
      } else {
        throw const _WorkerFailure('Invalid worker arguments.');
      }
    }
    if (action == null || outputDirectory == null) {
      throw const _WorkerFailure('Invalid worker arguments.');
    }
    return _Options(action, outputDirectory);
  }
}

class _WorkerFailure implements Exception {
  const _WorkerFailure(this.message);

  final String message;
}
