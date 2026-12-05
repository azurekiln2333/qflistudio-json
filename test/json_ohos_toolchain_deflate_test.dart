import 'dart:io';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:qfli_json/json/json_ohos_toolchain_deflate.dart';

// One final dynamic block: 256 zero literal lengths, EOB, one distance length,
// then EOB. Two symbol-18 repeats encode the 256 zeros in a finite header.
Uint8List _dynamicEmpty({
  int literalBits = 1,
  int distanceBits = 0,
  bool incompleteCodeTree = false,
}) {
  final bits = _VectorBits();
  bits.little(1, 1); // BFINAL.
  bits.little(2, 2); // Dynamic Huffman.
  bits.little(0, 5); // 257 literal/length entries.
  bits.little(0, 5); // One distance entry.
  bits.little(14, 4); // Eighteen code-length entries in RFC order.
  const order = [16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1];
  final width = incompleteCodeTree ? 3 : 2;
  for (final symbol in order) {
    bits.little([0, 1, 2, 18].contains(symbol) ? width : 0, 3);
  }
  bits.code(3, width); // Symbol 18: repeat 138 zero lengths.
  bits.little(127, 7);
  bits.code(3, width); // Symbol 18: repeat 118 zero lengths.
  bits.little(107, 7);
  bits.code(literalBits, width); // EOB's literal/length code length.
  bits.code(distanceBits, width);
  bits.code(0, literalBits); // The sole EOB code is canonical zero.
  return bits.bytes();
}

class _VectorBits {
  final _bits = <int>[];

  void little(int value, int count) {
    for (var bit = 0; bit < count; bit++) {
      _bits.add((value >> bit) & 1);
    }
  }

  void code(int value, int count) {
    for (var bit = count - 1; bit >= 0; bit--) {
      _bits.add((value >> bit) & 1);
    }
  }

  Uint8List bytes() {
    final result = Uint8List((_bits.length + 7) ~/ 8);
    for (var index = 0; index < _bits.length; index++) {
      result[index ~/ 8] |= _bits[index] << (index & 7);
    }
    return result;
  }
}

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

  test('rejects incomplete code-length, literal and distance Huffman trees', () {
    for (final stream in [
      _dynamicEmpty(incompleteCodeTree: true),
      _dynamicEmpty(literalBits: 2),
      _dynamicEmpty(distanceBits: 2),
    ]) {
      expect(
        () => JsonOhosToolchainDeflate.validate(stream, 0),
        throwsFormatException,
      );
      expect(
        () => ZLibDecoder(raw: true).convert(stream),
        throwsFormatException,
      );
    }
  });

  test('retains the single one-bit literal and empty distance exceptions', () {
    for (final distanceBits in [0, 1]) {
      final stream = _dynamicEmpty(distanceBits: distanceBits);
      JsonOhosToolchainDeflate.validate(stream, 0);
      expect(ZLibDecoder(raw: true).convert(stream), isEmpty);
    }
  });
}
