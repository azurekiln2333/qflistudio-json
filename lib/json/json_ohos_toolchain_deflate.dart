import 'dart:typed_data';

/// Verifies one complete RFC 1951 stream before the platform inflater runs.
/// Dart's raw inflater alone does not prove BFINAL or full input consumption.
abstract final class JsonOhosToolchainDeflate {
  static void validate(Uint8List bytes, int expectedSize) {
    final bits = _Bits(bytes);
    var produced = 0;
    var last = false;
    while (!last) {
      last = bits.read(1) == 1;
      final type = bits.read(2);
      if (type == 0) {
        bits.align();
        final length = bits.read(16);
        if ((length ^ bits.read(16)) != 65535) _invalid();
        bits.skipBytes(length);
        produced += length;
      } else if (type == 1 || type == 2) {
        final (_Huffman, _Huffman) trees;
        if (type == 1) {
          trees = (
            _Huffman([
              ...List.filled(144, 8),
              ...List.filled(112, 9),
              ...List.filled(24, 7),
              ...List.filled(8, 8),
            ]),
            _Huffman(List.filled(32, 5)),
          );
        } else {
          trees = _dynamicTrees(bits);
        }
        while (true) {
          final symbol = trees.$1.read(bits);
          if (symbol < 256) {
            produced++;
          } else if (symbol == 256) {
            break;
          } else {
            if (symbol > 285) _invalid();
            final index = symbol - 257;
            final length = _lengthBase[index] + bits.read(_lengthExtra[index]);
            final distanceSymbol = trees.$2.read(bits);
            if (distanceSymbol > 29) _invalid();
            final distance =
                _distanceBase[distanceSymbol] +
                bits.read(_distanceExtra[distanceSymbol]);
            if (distance > produced) _invalid();
            produced += length;
          }
          if (produced > expectedSize) _invalid();
        }
      } else {
        _invalid();
      }
      if (produced > expectedSize) _invalid();
    }
    if (produced != expectedSize || bits.bytesConsumed != bytes.length) {
      _invalid();
    }
  }

  static (_Huffman, _Huffman) _dynamicTrees(_Bits bits) {
    final literals = bits.read(5) + 257;
    final distances = bits.read(5) + 1;
    final codes = bits.read(4) + 4;
    if (literals > 286) _invalid();
    const order = [16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15];
    final codeLengths = List.filled(19, 0);
    for (var index = 0; index < codes; index++) {
      codeLengths[order[index]] = bits.read(3);
    }
    final codeTree = _Huffman(codeLengths);
    final lengths = <int>[];
    final total = literals + distances;
    while (lengths.length < total) {
      final symbol = codeTree.read(bits);
      if (symbol <= 15) {
        lengths.add(symbol);
      } else {
        final int repeat;
        final int length;
        if (symbol == 16) {
          if (lengths.isEmpty) _invalid();
          repeat = 3 + bits.read(2);
          length = lengths.last;
        } else if (symbol == 17) {
          repeat = 3 + bits.read(3);
          length = 0;
        } else if (symbol == 18) {
          repeat = 11 + bits.read(7);
          length = 0;
        } else {
          return _invalid();
        }
        if (repeat > total - lengths.length) _invalid();
        lengths.addAll(List.filled(repeat, length));
      }
    }
    if (lengths[256] == 0) _invalid();
    return (
      _Huffman(lengths.sublist(0, literals), allowSingleSymbol: true),
      _Huffman(
        lengths.sublist(literals),
        allowEmpty: true,
        allowSingleSymbol: true,
      ),
    );
  }

  static const _lengthBase = [
    3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27,
    31, 35, 43, 51, 59, 67, 83, 99, 115, 131, 163, 195, 227, 258,
  ];
  static const _lengthExtra = [
    0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2,
    2, 3, 3, 3, 3, 4, 4, 4, 4, 5, 5, 5, 5, 0,
  ];
  static const _distanceBase = [
    1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129,
    193, 257, 385, 513, 769, 1025, 1537, 2049, 3073, 4097,
    6145, 8193, 12289, 16385, 24577,
  ];
  static const _distanceExtra = [
    0, 0, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6,
    6, 7, 7, 8, 8, 9, 9, 10, 10, 11, 11, 12, 12, 13, 13,
  ];

  static Never _invalid() => throw const FormatException('Invalid complete deflate stream.');
}

class _Bits {
  _Bits(this.bytes);

  final Uint8List bytes;
  int position = 0;

  int get bytesConsumed => (position + 7) ~/ 8;

  int read(int count) {
    if (position + count > bytes.length * 8) JsonOhosToolchainDeflate._invalid();
    var result = 0;
    for (var bit = 0; bit < count; bit++) {
      result |= ((bytes[position >> 3] >> (position & 7)) & 1) << bit;
      position++;
    }
    return result;
  }

  void align() => position = bytesConsumed * 8;

  void skipBytes(int count) {
    if ((position & 7) != 0 || position + count * 8 > bytes.length * 8) {
      JsonOhosToolchainDeflate._invalid();
    }
    position += count * 8;
  }
}

class _Huffman {
  _Huffman(
    List<int> lengths, {
    bool allowEmpty = false,
    bool allowSingleSymbol = false,
  }) {
    final counts = List.filled(16, 0);
    for (final length in lengths) {
      if (length < 0 || length > 15) JsonOhosToolchainDeflate._invalid();
      if (length > 0) counts[length]++;
    }
    var remaining = 1;
    var symbols = 0;
    for (var length = 1; length <= 15; length++) {
      remaining = remaining * 2 - counts[length];
      symbols += counts[length];
      if (remaining < 0) JsonOhosToolchainDeflate._invalid();
    }
    if (symbols == 0) {
      if (!allowEmpty) JsonOhosToolchainDeflate._invalid();
      return;
    }
    // zlib inflate_table permits an incomplete LENS/DISTS tree only for one
    // one-bit symbol. The code-length alphabet must always be complete.
    if (remaining > 0 && !(allowSingleSymbol && symbols == 1 && counts[1] == 1)) {
      JsonOhosToolchainDeflate._invalid();
    }
    final next = List.filled(16, 0);
    var code = 0;
    for (var length = 1; length <= 15; length++) {
      code = (code + counts[length - 1]) << 1;
      next[length] = code;
    }
    for (var symbol = 0; symbol < lengths.length; symbol++) {
      final length = lengths[symbol];
      if (length != 0) _symbols[(1 << length) | next[length]++] = symbol;
    }
  }

  final _symbols = <int, int>{};

  int read(_Bits bits) {
    var code = 0;
    for (var length = 1; length <= 15; length++) {
      // RFC 1951 transmits Huffman codes most-significant bit first.
      code = (code << 1) | bits.read(1);
      final symbol = _symbols[(1 << length) | code];
      if (symbol != null) return symbol;
    }
    return JsonOhosToolchainDeflate._invalid();
  }
}
