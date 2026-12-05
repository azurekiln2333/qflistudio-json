import 'dart:io';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:qfli_json/json/json_ohos_toolchain_deflate.dart';

void main() {
  test('accepts complete platform streams with literals and back-references', () {
    for (final bytes in [
      <int>[],
      [0x7b, 0x7d],
      List.generate(256, (index) => index),
      List.filled(256 * 1024, 0x61),
      List.generate(100000, (index) => (index * 73 + index ~/ 17) & 255),
    ]) {
      final compressed = Uint8List.fromList(ZLibEncoder(raw: true).convert(bytes));
      JsonOhosToolchainDeflate.validate(compressed, bytes.length);
    }
  });

  test('rejects incomplete final blocks, extra bytes and wrong decoded size', () {
    const complete = [1, 2, 0, 0xfd, 0xff, 0x7b, 0x7d];
    JsonOhosToolchainDeflate.validate(Uint8List.fromList(complete), 2);
    for (final invalid in [
      [0, 2, 0, 0xfd, 0xff, 0x7b, 0x7d],
      [...complete, 0],
      [...complete, ...complete],
      [1, 2, 0, 0xfd, 0xff, 0x7b],
      [7],
    ]) {
      expect(
        () => JsonOhosToolchainDeflate.validate(Uint8List.fromList(invalid), 2),
        throwsFormatException,
      );
    }
    for (final size in [0, 1, 3]) {
      expect(
        () => JsonOhosToolchainDeflate.validate(Uint8List.fromList(complete), size),
        throwsFormatException,
      );
    }
  });
}
