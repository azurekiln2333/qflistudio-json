import 'dart:convert';
import 'dart:typed_data';

import 'json_workbench.dart';

/// Product operations only; transport actions and runtime ownership stay outside.
enum JsonToolchainAction { validate, format }

enum JsonToolchainFailure {
  inputTooLarge,
  invalidUtf8,
  invalidJson,
  outputTooLarge,
}

/// A parser diagnostic with the same UTF-16 range as the product editor.
class JsonToolchainProblem {
  const JsonToolchainProblem({
    required this.message,
    required this.startOffset,
    required this.endOffset,
    required this.line,
    required this.column,
  });

  final String message;

  /// Zero-based, half-open UTF-16 offsets. At EOF the range is empty.
  final int startOffset;
  final int endOffset;

  /// One-based parser line and UTF-16 column, preserving CRLF handling.
  final int line;
  final int column;
}

/// Immutable product data, not a platform capability or a transport response.
class JsonToolchainResult {
  JsonToolchainResult._({
    required this.valid,
    List<JsonToolchainProblem> problems = const [],
    List<int>? formattedBytes,
    this.failure,
    this.message,
  }) : problems = List<JsonToolchainProblem>.unmodifiable(problems),
       formattedBytes = formattedBytes == null
           ? null
           : List<int>.unmodifiable(formattedBytes);

  /// Null when the byte limit or UTF-8 decoder prevents inspection.
  /// True still means valid JSON if formatting exceeds the output limit.
  final bool? valid;
  final List<JsonToolchainProblem> problems;

  /// Complete UTF-8 document on successful format; never partial output.
  /// Validate, invalid input and failed formatting leave this null.
  final List<int>? formattedBytes;
  final JsonToolchainFailure? failure;
  final String? message;

  bool get succeeded => valid == true && failure == null;
}

/// Reuses the product parser without files, Core APIs or a runtime dependency.
/// Callers own isolation, cancellation, transport limits and artifact storage.
abstract final class JsonToolchainAdapter {
  /// The existing runner caps on-disk bytes separately from parser UTF-16 units.
  static const maximumInputBytes = JsonWorkbench.maximumLength;

  static JsonToolchainResult execute({
    required JsonToolchainAction action,
    required Uint8List sourceBytes,
  }) {
    if (sourceBytes.length > maximumInputBytes) {
      return JsonToolchainResult._(
        valid: null,
        failure: JsonToolchainFailure.inputTooLarge,
        message: 'Input exceeds the 2 MiB UTF-8 byte limit.',
      );
    }

    final String source;
    try {
      source = utf8.decode(sourceBytes, allowMalformed: false);
    } on FormatException {
      // A decoder byte offset is not a position in a decoded JSON document.
      return JsonToolchainResult._(
        valid: null,
        failure: JsonToolchainFailure.invalidUtf8,
        message: 'Input is not valid UTF-8.',
      );
    }

    final inspection = JsonWorkbench.inspect(source);
    if (!inspection.valid) {
      return JsonToolchainResult._(
        valid: false,
        failure: JsonToolchainFailure.invalidJson,
        message: inspection.problems.first.message,
        problems: [
          for (final problem in inspection.problems)
            JsonToolchainProblem(
              message: problem.message,
              startOffset: problem.offset,
              endOffset: problem.offset < source.length
                  ? problem.offset + 1
                  : problem.offset,
              line: problem.line,
              column: problem.column,
            ),
        ],
      );
    }

    if (action == JsonToolchainAction.validate) {
      return JsonToolchainResult._(valid: true);
    }

    try {
      // The product formatter guards expansion before encoding. Successful
      // parsing already establishes its supported value, node and depth bounds.
      final formatted = inspection.formatted;
      return JsonToolchainResult._(
        valid: true,
        formattedBytes: utf8.encode(formatted),
      );
    } on FormatException catch (error) {
      return JsonToolchainResult._(
        valid: true,
        failure: JsonToolchainFailure.outputTooLarge,
        message: error.message,
      );
    }
  }
}
